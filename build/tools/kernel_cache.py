#!/usr/bin/env python3
"""Content-addressed LRU kernel build output cache for Make and Kleaf builds."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import datetime
import fcntl
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time

SCHEMA_MAKE = 'make-v1'
SCHEMA_KLEAF = 'kleaf-v1'
ZSTD_BIN = '/usr/bin/zstd'
COPY_CHUNK_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_GB = 80.0
MIN_FREE_BYTES = 4 * 1024 * 1024 * 1024
STALE_TMP_AGE_S = 3600

# Make outputs needed after modules_install and external module builds.
MAKE_REQUIRED_PATHS = (
    'System.map',
    'include/config/kernel.release',
)
MAKE_OPTIONAL_PATHS = (
    'scripts/sign-file',
    'scripts/dtc',
    'Module.symvers',
)


def _log(msg: str) -> None:
    sys.stderr.write(f'[kernel-cache] {msg}\n')
    sys.stderr.flush()


def _get_cache_dir() -> Path | None:
    if os.environ.get('KERNEL_CACHE_DISABLE') == '1':
        return None
    raw = os.environ.get('KERNEL_CACHE_DIR', '').strip()
    if not raw:
        return None
    cache_dir = Path(raw)
    # Require the cache root to exist so an unmounted network share never
    # causes writes to fall through onto the local root filesystem.
    if not cache_dir.is_dir():
        _log(f'SKIP: cache dir missing or unmounted: {cache_dir}')
        return None
    if not os.access(cache_dir, os.R_OK | os.W_OK | os.X_OK):
        _log(f'SKIP: cache dir not writable: {cache_dir}')
        return None
    return cache_dir


def _get_max_bytes() -> int:
    raw = os.environ.get('KERNEL_CACHE_MAX_GB', '').strip()
    if not raw:
        gb = DEFAULT_MAX_GB
    else:
        try:
            gb = float(raw)
        except ValueError:
            gb = -1.0
        if not math.isfinite(gb) or gb <= 0:
            _log(
                f'WARN invalid KERNEL_CACHE_MAX_GB={raw!r}; '
                f'using default {DEFAULT_MAX_GB:g}GiB'
            )
            gb = DEFAULT_MAX_GB
    return int(gb * (1024**3))


@contextmanager
def _cache_lock(cache_dir: Path, exclusive: bool):
    """Hold an flock to serialize eviction against concurrent restores."""
    fd: int | None = None
    home = os.environ.get('HOME', '')
    if home:
        candidate = Path(home) / '.cache' / 'kernel-cache.lock'
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(candidate, os.O_CREAT | os.O_RDWR, 0o660)
        except OSError:
            fd = None
    if fd is None:
        fd = os.open(cache_dir / '.lock', os.O_CREAT | os.O_RDWR, 0o660)
    try:
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(fd, mode)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _run_capture(
    cmd: list[str], cwd: Path | None = None, timeout: int = 30
) -> tuple[int, str]:
    try:
        res = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return 1, ''
    return res.returncode, res.stdout


def _find_git_root(path: Path) -> Path | None:
    target = path if path.is_dir() else path.parent
    if not target.exists():
        return None
    rc, out = _run_capture(
        ['git', '-C', str(target), 'rev-parse', '--show-toplevel']
    )
    if rc != 0 or not out.strip():
        return None
    return Path(os.path.realpath(out.strip()))


def _inspect_git_repo(repo_root: Path) -> tuple[str | None, str | None]:
    """Return (head_sha, error_reason) for a clean git repository."""
    rc, head = _run_capture(['git', '-C', str(repo_root), 'rev-parse', 'HEAD'])
    if rc != 0 or not head.strip():
        return None, f'unreadable git HEAD in {repo_root}'
    rc, status = _run_capture(
        [
            'git',
            '-C',
            str(repo_root),
            'status',
            '--porcelain=v1',
            '--untracked-files=normal',
        ],
        timeout=60,
    )
    if rc != 0:
        return None, f'git status failed in {repo_root}'
    if status.strip():
        return None, f'dirty git repo: {repo_root}'
    return head.strip(), None


def _rel_label(path: Path, build_top: Path) -> str:
    try:
        return str(path.relative_to(build_top))
    except ValueError:
        return str(path)


def _scan_external_symlinks(
    root: Path, max_depth: int, repo_roots: set[Path]
) -> str | None:
    """Collect nested git repos and external symlink target repos under root."""
    real_root = Path(os.path.realpath(root))
    base_depth = len(root.parts)
    for cur, dirnames, filenames in os.walk(root, followlinks=False):
        cur_path = Path(cur)
        depth = len(cur_path.parts) - base_depth
        if depth > 0 and ('.git' in dirnames or '.git' in filenames):
            repo_roots.add(Path(os.path.realpath(cur_path)))
        dirnames[:] = [d for d in dirnames if d != '.git']
        names_to_check = list(filenames) + list(dirnames)
        for name in names_to_check:
            entry = cur_path / name
            if not entry.is_symlink():
                continue
            resolved = Path(os.path.realpath(entry))
            if not resolved.exists():
                continue
            try:
                resolved.relative_to(real_root)
                continue
            except ValueError:
                pass
            ext_repo = _find_git_root(resolved)
            if ext_repo is None:
                return f'external symlink target outside git: {entry}'
            repo_roots.add(ext_repo)
        if depth >= max_depth:
            dirnames[:] = []
    return None


def _collect_repos_under(root: Path, max_depth: int) -> set[Path]:
    found: set[Path] = set()
    if not root.is_dir():
        return found
    base_depth = len(root.parts)
    for cur, dirnames, filenames in os.walk(root, followlinks=False):
        cur_path = Path(cur)
        if '.git' in dirnames or '.git' in filenames:
            found.add(Path(os.path.realpath(cur_path)))
            dirnames[:] = []
            continue
        depth = len(cur_path.parts) - base_depth
        if depth >= max_depth:
            dirnames[:] = []
            continue
        dirnames[:] = [
            d
            for d in dirnames
            if d not in ('.git', 'out') and not d.startswith('bazel-')
        ]
    return found


def _hash_kernel_config(config_path: Path) -> tuple[str, bool, bool]:
    h = hashlib.sha256()
    has_modules = False
    has_module_sig = False
    with config_path.open('r', encoding='utf-8', errors='replace') as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if line.startswith('CONFIG_') or (
                line.startswith('# CONFIG_') and line.endswith(' is not set')
            ):
                h.update(line.encode('utf-8'))
                h.update(b'\n')
                if line.endswith('=m'):
                    has_modules = True
                if line in ('CONFIG_MODULE_SIG=y', 'CONFIG_MODULE_SIG_FORMAT=y'):
                    has_module_sig = True
    return h.hexdigest(), has_modules, has_module_sig


def _normalize_make_flags(raw_flags: str, build_top: str) -> list[str]:
    try:
        tokens = shlex.split(raw_flags)
    except ValueError:
        tokens = raw_flags.split()
    out: list[str] = []
    skip_next = False
    for tok in tokens:
        if skip_next:
            skip_next = False
            continue
        if tok == '-j':
            skip_next = True
            continue
        if re.fullmatch(r'-j\d*', tok):
            continue
        if build_top:
            tok = tok.replace(build_top, '$TOP')
        out.append(tok)
    return out


def _normalize_kernel_cc(raw_cc: str) -> str:
    # Strip any ccache prefix from CC="..." so ccache on/off shares keys.
    cleaned = re.sub(r'(CC=["\']?)[^\s"\']*ccache\s+', r'\1', raw_cc)
    return ' '.join(cleaned.split())


def _tool_hashes(build_top: Path) -> dict[str, str]:
    rel_paths = (
        'vendor/404/build/tasks/kernel.mk',
        'vendor/404/config/BoardConfigKernel.mk',
        'vendor/404/build/tools/kernel_cache.py',
    )
    hashes: dict[str, str] = {}
    for rel in rel_paths:
        full = build_top / rel
        if full.is_file():
            hashes[rel] = _sha256_file(full)
    return hashes


def _inspect_repos_parallel(
    repo_roots: set[Path], build_top: Path
) -> tuple[dict[str, str] | None, str | None]:
    sorted_roots = sorted(repo_roots)
    results: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {
            pool.submit(_inspect_git_repo, root): root for root in sorted_roots
        }
        for fut, root in futures.items():
            sha, err = fut.result()
            if err or sha is None:
                return None, err or f'failed inspecting {root}'
            results[_rel_label(root, build_top)] = sha
    return results, None


def _cmd_key_make(args: argparse.Namespace) -> int:
    if _get_cache_dir() is None:
        return 1
    build_top = Path(os.path.realpath(args.build_top))
    kernel_src = Path(args.kernel_src)
    if not kernel_src.is_absolute():
        kernel_src = build_top / kernel_src
    kernel_config = Path(args.kernel_config)
    if not kernel_config.is_file():
        _log(f'SKIP: missing kernel config: {kernel_config}')
        return 1

    repo_roots: set[Path] = set()
    main_repo = _find_git_root(kernel_src)
    if main_repo is None:
        _log(f'SKIP: kernel source is not a git repo: {kernel_src}')
        return 1
    repo_roots.add(main_repo)

    err = _scan_external_symlinks(kernel_src, 4, repo_roots)
    if err:
        _log(f'SKIP: {err}')
        return 1

    # Capture sibling repos such as <kernel_src>-devicetrees and -modules.
    sibling_prefix = f'{kernel_src.name}-'
    if kernel_src.parent.is_dir():
        for entry in kernel_src.parent.iterdir():
            if not entry.name.startswith(sibling_prefix) or not entry.is_dir():
                continue
            sub_repos = _collect_repos_under(entry, 2)
            if sub_repos:
                repo_roots.update(sub_repos)
            else:
                sib_repo = _find_git_root(entry)
                if sib_repo is not None:
                    repo_roots.add(sib_repo)

    ext_root_raw = args.ext_module_root.strip()
    ext_modules = [m for m in args.ext_modules.split() if m]
    if ext_root_raw:
        ext_root = Path(ext_root_raw)
        if not ext_root.is_absolute():
            ext_root = build_top / ext_root
        ext_root_repo = _find_git_root(ext_root)
        if ext_root_repo is not None:
            repo_roots.add(ext_root_repo)
        for spec in ext_modules:
            mod_rel = spec.split(':', 1)[0]
            mod_dir = ext_root / mod_rel
            if not mod_dir.exists():
                _log(f'SKIP: external module dir missing: {mod_dir}')
                return 1
            mod_repo = _find_git_root(mod_dir)
            if mod_repo is None:
                _log(f'SKIP: external module is not in a git repo: {mod_dir}')
                return 1
            repo_roots.add(mod_repo)
            err = _scan_external_symlinks(mod_dir, 2, repo_roots)
            if err:
                _log(f'SKIP: {err}')
                return 1

    kconfig_ext = args.kconfig_ext_prefix.strip()
    if kconfig_ext:
        kc_path = Path(kconfig_ext)
        if not kc_path.is_absolute():
            kc_path = build_top / kc_path
        if kc_path.exists():
            kc_repo = _find_git_root(kc_path)
            if kc_repo is None:
                _log(f'SKIP: kconfig ext prefix outside git: {kc_path}')
                return 1
            repo_roots.add(kc_repo)

    has_rust = (kernel_src / 'rust' / 'bindings' / 'bindings_helper.h').is_file()
    tool_rel_paths = [
        'prebuilts/build-tools',
        'prebuilts/kernel-build-tools',
        'prebuilts/tools-lineage',
        'external/dtc',
    ]
    if 'x86_64-linux-glibc2.17-4.8' in args.make_flags:
        tool_rel_paths.append(
            'prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8'
        )
    if has_rust:
        tool_rel_paths.extend(
            (
                'prebuilts/clang-tools',
                'prebuilts/rust-toolchain/linux-x86',
            )
        )
    for rel in tool_rel_paths:
        tool_dir = build_top / rel
        if not tool_dir.is_dir():
            _log(f'SKIP: build tool dir missing: {tool_dir}')
            return 1
        tool_repo = _find_git_root(tool_dir)
        if tool_repo is None:
            _log(f'SKIP: build tool dir is not a git repo: {tool_dir}')
            return 1
        repo_roots.add(tool_repo)

    repos, err = _inspect_repos_parallel(repo_roots, build_top)
    if err or repos is None:
        _log(f'SKIP: {err}')
        return 1

    config_sha, has_modules, has_module_sig = _hash_kernel_config(kernel_config)
    if args.has_system_modules and has_module_sig:
        _log(
            'SKIP: SYSTEM_KERNEL_MODULES requires signing_key.pem '
            '(CONFIG_MODULE_SIG / CONFIG_MODULE_SIG_FORMAT)'
        )
        return 1
    clang_bin = Path(args.clang_path) / 'bin' / 'clang'
    lld_bin = Path(args.clang_path) / 'bin' / 'ld.lld'
    rc_c, clang_out = _run_capture([str(clang_bin), '--version'])
    rc_l, lld_out = _run_capture([str(lld_bin), '--version'])
    if rc_c != 0 or rc_l != 0:
        _log(f'SKIP: failed probing clang/lld in {args.clang_path}')
        return 1
    clang_ver = '\n'.join(clang_out.splitlines()[:2])
    lld_ver = lld_out.splitlines()[0] if lld_out else ''

    afdo_sha = ''
    afdo_raw = args.afdo_profile.strip()
    if afdo_raw and afdo_raw != 'none':
        afdo_path = Path(afdo_raw)
        if not afdo_path.is_absolute():
            afdo_path = build_top / afdo_path
        if afdo_path.is_file():
            afdo_sha = _sha256_file(afdo_path)

    rust_ver = args.rust_version.strip() if has_rust else ''

    dts_dir = kernel_src / 'arch' / args.kernel_arch / 'boot' / 'dts'
    payload = {
        'schema': SCHEMA_MAKE,
        'kernel_src': _rel_label(Path(os.path.realpath(kernel_src)), build_top),
        'kernel_arch': args.kernel_arch,
        'image_name': args.image_name,
        'cross_compile': args.cross_compile.strip(),
        'clang_triple': args.clang_triple.strip(),
        'kernel_cc': _normalize_kernel_cc(args.kernel_cc),
        'make_flags': _normalize_make_flags(args.make_flags, str(build_top)),
        'ext_module_root': ext_root_raw,
        'ext_modules': ext_modules,
        'kconfig_ext_prefix': kconfig_ext,
        'has_dts_dir': dts_dir.is_dir(),
        'has_modules': has_modules,
        'config_sha256': config_sha,
        'clang_version': clang_ver,
        'lld_version': lld_ver,
        'afdo_sha256': afdo_sha,
        'rust_version': rust_ver,
        'build_variant': args.build_variant.strip(),
        'repos': repos,
        'tools': _tool_hashes(build_top),
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(',', ':')).encode(
            'utf-8'
        )
    ).hexdigest()
    print(digest)
    return 0


def _cmd_key_kleaf(args: argparse.Namespace) -> int:
    if _get_cache_dir() is None:
        return 1
    build_top = Path(os.path.realpath(args.build_top))
    kernel_path = Path(os.path.realpath(args.kernel_path))
    manifest_xml = Path(args.manifest_xml)
    if not kernel_path.is_dir() or not manifest_xml.is_file():
        _log(f'SKIP: missing kleaf path or manifest: {kernel_path}')
        return 1

    repo_roots = _collect_repos_under(kernel_path, 6)
    project_list = build_top / '.repo' / 'project.list'
    prefix = f'kernel/platform/kernel-{args.kernel_version}/'
    if project_list.is_file():
        with project_list.open('r', encoding='utf-8', errors='replace') as fh:
            for line in fh:
                rel = line.strip()
                if rel.startswith(prefix):
                    proj = build_top / rel
                    if proj.is_dir():
                        repo_roots.add(Path(os.path.realpath(proj)))

    if not repo_roots:
        _log(f'SKIP: no git repos found under {kernel_path}')
        return 1

    repos, err = _inspect_repos_parallel(repo_roots, build_top)
    if err or repos is None:
        _log(f'SKIP: {err}')
        return 1

    # Capture linkfiles and non-repo top-level symlinks under kernel_path.
    top_symlinks: dict[str, str] = {}
    for cur, dirnames, filenames in os.walk(kernel_path, followlinks=False):
        cur_path = Path(cur)
        real_cur = Path(os.path.realpath(cur_path))
        if real_cur in repo_roots:
            dirnames[:] = []
            continue
        dirnames[:] = [
            d
            for d in dirnames
            if d not in ('.git', 'out') and not d.startswith('bazel-')
        ]
        for name in list(filenames) + list(dirnames):
            entry = cur_path / name
            if entry.is_symlink():
                rel = str(entry.relative_to(kernel_path))
                top_symlinks[rel] = os.readlink(entry)

    payload = {
        'schema': SCHEMA_KLEAF,
        'kernel_version': args.kernel_version,
        'kernel_src': args.kernel_src,
        'platform_target': args.platform_target,
        'kernel_arch': args.kernel_arch,
        'image_name': args.image_name,
        'bazel_flags': ' '.join(args.bazel_flags.split()),
        'build_variant': args.build_variant.strip(),
        'manifest_sha256': _sha256_file(manifest_xml),
        'repos': repos,
        'top_symlinks': top_symlinks,
        'tools': _tool_hashes(build_top),
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(',', ':')).encode(
            'utf-8'
        )
    ).hexdigest()
    print(digest)
    return 0


def _rmtree_force(path: Path) -> None:
    if not path.exists() and not path.is_symlink():
        return

    def _onexc(func, p, _exc):
        try:
            os.chmod(os.path.dirname(p), 0o700)
            os.chmod(p, 0o700)
        except OSError:
            pass
        func(p)

    if path.is_symlink() or path.is_file():
        path.unlink()
    else:
        shutil.rmtree(path, onexc=_onexc)


def _archive_ext() -> str:
    if os.path.isfile(ZSTD_BIN) and os.access(ZSTD_BIN, os.X_OK):
        return '.tar.zst'
    return '.tar.gz'


def _find_entry_archive(entries_dir: Path, key: str) -> Path | None:
    for ext in ('.tar.zst', '.tar.gz'):
        candidate = entries_dir / f'{key}{ext}'
        if candidate.is_file():
            return candidate
    return None


def _add_path_to_tar(
    tf: tarfile.TarFile,
    src: Path,
    arcname: str,
    skip_kbuild_links: bool = False,
) -> None:
    if src.is_symlink() or src.is_file():
        tf.add(str(src), arcname=arcname, recursive=False)
        return
    if not src.is_dir():
        return
    tf.add(str(src), arcname=arcname, recursive=False)
    for cur, dirnames, filenames in os.walk(src, followlinks=False):
        dirnames.sort()
        filenames.sort()
        cur_path = Path(cur)
        rel_dir = cur_path.relative_to(src)
        for name in dirnames:
            full = cur_path / name
            if (
                skip_kbuild_links
                and full.is_symlink()
                and name in ('build', 'source')
            ):
                continue
            rel = str(rel_dir / name) if str(rel_dir) != '.' else name
            tf.add(str(full), arcname=f'{arcname}/{rel}', recursive=False)
        for name in filenames:
            full = cur_path / name
            if (
                skip_kbuild_links
                and full.is_symlink()
                and name in ('build', 'source')
            ):
                continue
            rel = str(rel_dir / name) if str(rel_dir) != '.' else name
            tf.add(str(full), arcname=f'{arcname}/{rel}', recursive=False)


def _pack_archive(
    dest_file: Path,
    mode: str,
    kernel_out: Path,
    kernel_arch: str,
    modules_out: Path | None,
) -> None:
    use_zstd = dest_file.name.endswith('.tar.zst')
    if use_zstd:
        proc = subprocess.Popen(
            [ZSTD_BIN, '-T0', '-3', '-q', '-o', str(dest_file)],
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None
        try:
            with tarfile.open(fileobj=proc.stdin, mode='w|') as tf:
                _populate_tar(tf, mode, kernel_out, kernel_arch, modules_out)
        finally:
            proc.stdin.close()
        raw_err = proc.stderr.read() if proc.stderr else b''
        stderr = raw_err.decode('utf-8', errors='replace').strip()
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f'zstd pack failed (rc={rc}): {stderr}')
    else:
        with gzip.open(dest_file, 'wb', compresslevel=3) as gz:
            with tarfile.open(fileobj=gz, mode='w|') as tf:
                _populate_tar(tf, mode, kernel_out, kernel_arch, modules_out)


def _populate_tar(
    tf: tarfile.TarFile,
    mode: str,
    kernel_out: Path,
    kernel_arch: str,
    modules_out: Path | None,
) -> None:
    if mode == 'kleaf':
        for entry in sorted(kernel_out.iterdir()):
            _add_path_to_tar(tf, entry, entry.name)
        return

    boot_rel = Path('arch') / kernel_arch / 'boot'
    boot_src = kernel_out / boot_rel
    if boot_src.exists():
        _add_path_to_tar(tf, boot_src, f'kernel_out/{boot_rel}')
    for rel in MAKE_REQUIRED_PATHS + MAKE_OPTIONAL_PATHS:
        src = kernel_out / rel
        if src.exists() or src.is_symlink():
            _add_path_to_tar(tf, src, f'kernel_out/{rel}')
    if modules_out is not None:
        mods_src = modules_out / 'lib' / 'modules'
        if mods_src.is_dir():
            _add_path_to_tar(
                tf,
                mods_src,
                'modules_intermediates/lib/modules',
                skip_kbuild_links=True,
            )


def _safe_relpath(raw_name: str) -> Path:
    cleaned = raw_name
    while cleaned.startswith('./'):
        cleaned = cleaned[2:]
    if not cleaned or cleaned.startswith('/'):
        raise ValueError(f'unsafe tar path: {raw_name}')
    parts = Path(cleaned).parts
    if any(p in ('', '.', '..') for p in parts):
        raise ValueError(f'unsafe tar path traversal: {raw_name}')
    return Path(*parts)


def _extract_member(
    tf: tarfile.TarFile,
    member: tarfile.TarInfo,
    dest_root: Path,
    rel_path: Path,
    now: float,
    strip_prefix: str | None = None,
) -> None:
    target = dest_root / rel_path
    if member.isdir():
        target.mkdir(parents=True, exist_ok=True)
        os.chmod(target, (member.mode & 0o777) | 0o700)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        _rmtree_force(target)
    if member.issym():
        link_dest = (target.parent / member.linkname).resolve()
        root_real = dest_root.resolve()
        try:
            link_dest.relative_to(root_real)
        except ValueError as exc:
            raise ValueError(
                f'unsafe symlink escape: {member.name} -> {member.linkname}'
            ) from exc
        os.symlink(member.linkname, target)
        try:
            os.utime(target, (now, now), follow_symlinks=False)
        except (NotImplementedError, OSError):
            pass
        return
    if member.islnk():
        link_rel = _safe_relpath(member.linkname)
        if strip_prefix is not None:
            if len(link_rel.parts) < 2 or link_rel.parts[0] != strip_prefix:
                raise ValueError(
                    f'unsafe hardlink target: {member.name} -> {member.linkname}'
                )
            link_rel = Path(*link_rel.parts[1:])
        link_src = dest_root / link_rel
        os.link(link_src, target)
        return
    if member.isfile():
        src_fh = tf.extractfile(member)
        if src_fh is None:
            raise RuntimeError(f'cannot read tar member: {member.name}')
        with src_fh, target.open('wb') as dst_fh:
            shutil.copyfileobj(src_fh, dst_fh, length=1024 * 1024)
        # Keep exec bits while ensuring owner RW (Bazel outputs can be 0444).
        os.chmod(target, (member.mode & 0o777) | 0o600)
        os.utime(target, (now, now))
        return
    raise ValueError(f'unsupported tar member type: {member.name}')


def _unpack_archive(
    archive: Path,
    mode: str,
    kernel_out: Path,
    modules_out: Path | None,
) -> None:
    now = time.time()

    def _route_and_extract(tf: tarfile.TarFile) -> None:
        for member in tf:
            rel = _safe_relpath(member.name)
            if mode == 'kleaf':
                _extract_member(tf, member, kernel_out, rel, now)
                continue
            head = rel.parts[0]
            tail = Path(*rel.parts[1:]) if len(rel.parts) > 1 else None
            if head == 'kernel_out':
                if tail is not None:
                    _extract_member(
                        tf, member, kernel_out, tail, now,
                        strip_prefix='kernel_out',
                    )
            elif head == 'modules_intermediates':
                if modules_out is not None and tail is not None:
                    _extract_member(
                        tf, member, modules_out, tail, now,
                        strip_prefix='modules_intermediates',
                    )
            else:
                raise ValueError(f'unexpected make archive prefix: {head}')

    if archive.name.endswith('.tar.zst'):
        proc = subprocess.Popen(
            [ZSTD_BIN, '-d', '-T0', '-q', '-c', str(archive)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdout is not None
        try:
            with tarfile.open(fileobj=proc.stdout, mode='r|') as tf:
                _route_and_extract(tf)
        finally:
            proc.stdout.close()
        raw_err = proc.stderr.read() if proc.stderr else b''
        stderr = raw_err.decode('utf-8', errors='replace').strip()
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f'zstd unpack failed (rc={rc}): {stderr}')
    else:
        with gzip.open(archive, 'rb') as gz:
            with tarfile.open(fileobj=gz, mode='r|') as tf:
                _route_and_extract(tf)


def _copy_chunked(src: Path, dst: Path) -> None:
    with src.open('rb') as in_fh, dst.open('wb') as out_fh:
        while True:
            buf = in_fh.read(COPY_CHUNK_BYTES)
            if not buf:
                break
            out_fh.write(buf)
        out_fh.flush()


def _cleanup_stale_tmp(tmp_dir: Path, now: float) -> None:
    if not tmp_dir.is_dir():
        return
    try:
        for entry in os.scandir(tmp_dir):
            try:
                if now - entry.stat().st_mtime > STALE_TMP_AGE_S:
                    os.unlink(entry.path)
            except OSError:
                pass
    except OSError:
        pass


def _evict_lru(
    cache_dir: Path, entries_dir: Path, keep_key: str, max_bytes: int
) -> tuple[int, int, int]:
    """Evict oldest archives until size <= max_bytes and free >= floor."""
    items: list[tuple[float, str, Path, int]] = []
    meta_sizes: dict[str, int] = {}
    total_bytes = 0

    for entry in os.scandir(entries_dir):
        if not entry.is_file(follow_symlinks=False):
            continue
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        name = entry.name
        if name.endswith('.meta.json'):
            stem = name[: -len('.meta.json')]
            meta_sizes[stem] = st.st_size
            total_bytes += st.st_size
            continue
        for ext in ('.tar.zst', '.tar.gz'):
            if name.endswith(ext):
                stem = name[: -len(ext)]
                items.append((st.st_mtime, stem, Path(entry.path), st.st_size))
                total_bytes += st.st_size
                break

    try:
        vfs = os.statvfs(cache_dir)
        avail_bytes = vfs.f_bavail * vfs.f_frsize
    except OSError:
        avail_bytes = MIN_FREE_BYTES

    items.sort(key=lambda row: row[0])
    evicted = 0
    remaining_count = len(items)

    for _mtime, stem, archive_path, size_bytes in items:
        if total_bytes <= max_bytes and avail_bytes >= MIN_FREE_BYTES:
            break
        if stem == keep_key:
            continue
        reclaimed = 0
        try:
            archive_path.unlink()
            reclaimed += size_bytes
            remaining_count -= 1
            evicted += 1
        except OSError:
            continue
        meta_path = entries_dir / f'{stem}.meta.json'
        if meta_path.is_file():
            try:
                meta_path.unlink()
                reclaimed += meta_sizes.get(stem, 0)
            except OSError:
                pass
        total_bytes = max(0, total_bytes - reclaimed)
        avail_bytes += reclaimed

    return evicted, total_bytes, remaining_count


def _cmd_restore(args: argparse.Namespace) -> int:
    cache_dir = _get_cache_dir()
    if cache_dir is None:
        return 1
    entries_dir = cache_dir / 'entries'
    if not entries_dir.is_dir():
        _log(f'MISS mode={args.mode} key={args.key[:12]}')
        return 1

    kernel_out = Path(args.kernel_out)
    modules_out = Path(args.modules_out) if args.modules_out else None
    t0 = time.monotonic()

    corrupt = False
    try:
        with _cache_lock(cache_dir, exclusive=False):
            archive = _find_entry_archive(entries_dir, args.key)
            if archive is None:
                _log(f'MISS mode={args.mode} key={args.key[:12]}')
                return 1
            size_bytes = archive.stat().st_size
            kernel_out.mkdir(parents=True, exist_ok=True)
            if args.mode == 'make' and modules_out is not None:
                _rmtree_force(modules_out)
                modules_out.mkdir(parents=True, exist_ok=True)
            _unpack_archive(archive, args.mode, kernel_out, modules_out)

            # Verify expected outputs are present and non-empty.
            for expected in args.expect_file:
                exp_path = Path(expected)
                if not exp_path.is_file() or exp_path.stat().st_size == 0:
                    raise RuntimeError(f'missing expected file: {exp_path}')
            if args.require_modules:
                for rel in MAKE_REQUIRED_PATHS:
                    if not (kernel_out / rel).is_file():
                        raise RuntimeError(f'missing required file: {rel}')
                if modules_out is None or not (
                    modules_out / 'lib' / 'modules'
                ).is_dir():
                    raise RuntimeError('missing restored lib/modules')

            # Refresh mtime for LRU ordering.
            try:
                os.utime(archive, None)
            except OSError:
                pass
    except Exception as exc:  # noqa: BLE001 - restore must never break builds
        if isinstance(exc, (tarfile.TarError, gzip.BadGzipFile)) or (
            'zstd unpack failed' in str(exc)
        ):
            corrupt = True
        _log(
            f'WARN restore failed mode={args.mode} key={args.key[:12]}: {exc}; '
            'falling back to source build'
        )
        if args.mode == 'kleaf' and kernel_out.is_dir():
            for child in kernel_out.iterdir():
                if child.name != 'manifest.xml':
                    try:
                        _rmtree_force(child)
                    except OSError:
                        pass
        else:
            for expected in args.expect_file:
                try:
                    _rmtree_force(Path(expected))
                except OSError:
                    pass
            if modules_out is not None:
                try:
                    _rmtree_force(modules_out)
                except OSError:
                    pass
        if corrupt:
            try:
                with _cache_lock(cache_dir, exclusive=True):
                    bad = _find_entry_archive(entries_dir, args.key)
                    if bad is not None:
                        bad.unlink()
                    bad_meta = entries_dir / f'{args.key}.meta.json'
                    if bad_meta.is_file():
                        bad_meta.unlink()
            except OSError:
                pass
        return 1

    elapsed = time.monotonic() - t0
    _log(
        f'HIT mode={args.mode} key={args.key[:12]} '
        f'size={size_bytes / (1024 * 1024):.1f}MiB time={elapsed:.2f}s'
    )
    return 0


def _cmd_store(args: argparse.Namespace) -> int:
    cache_dir = _get_cache_dir()
    if cache_dir is None:
        return 0
    kernel_out = Path(args.kernel_out).resolve()
    modules_out = (
        Path(args.modules_out).resolve() if args.modules_out else None
    )
    entries_dir = cache_dir / 'entries'
    tmp_dir = cache_dir / 'tmp'
    ext = _archive_ext()
    local_tmp = (
        kernel_out.parent / f'.kernel_cache_stage.{os.getpid()}{ext}'
    )
    remote_tmp = tmp_dir / f'{args.key}.{os.getpid()}{ext}'
    remote_meta_tmp = tmp_dir / f'{args.key}.{os.getpid()}.meta.json'
    t0 = time.monotonic()

    try:
        entries_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir.mkdir(parents=True, exist_ok=True)
        _pack_archive(
            local_tmp, args.mode, kernel_out, args.kernel_arch, modules_out
        )
        size_bytes = local_tmp.stat().st_size
        max_bytes = _get_max_bytes()
        if size_bytes >= max_bytes:
            _log(
                f'SKIP store key={args.key[:12]}: archive '
                f'{size_bytes / (1024**3):.2f}GiB exceeds cap'
            )
            return 0

        meta = {
            'key': args.key,
            'mode': args.mode,
            'device': args.device,
            'size_bytes': size_bytes,
            'created_at': datetime.datetime.now(
                datetime.timezone.utc
            ).strftime('%Y-%m-%dT%H:%M:%SZ'),
        }

        with _cache_lock(cache_dir, exclusive=True):
            _copy_chunked(local_tmp, remote_tmp)
            final_archive = entries_dir / f'{args.key}{ext}'
            os.replace(remote_tmp, final_archive)
            remote_meta_tmp.write_text(
                json.dumps(meta, sort_keys=True) + '\n', encoding='utf-8'
            )
            os.replace(remote_meta_tmp, entries_dir / f'{args.key}.meta.json')
            _cleanup_stale_tmp(tmp_dir, time.time())
            evicted, total_bytes, count = _evict_lru(
                cache_dir, entries_dir, args.key, max_bytes
            )

        elapsed = time.monotonic() - t0
        max_gib = max_bytes / (1024**3)
        _log(
            f'STORED mode={args.mode} key={args.key[:12]} '
            f'size={size_bytes / (1024 * 1024):.1f}MiB time={elapsed:.2f}s '
            f'evicted={evicted} '
            f'total={total_bytes / (1024**3):.2f}/{max_gib:.0f}GiB '
            f'({count} entries)'
        )
    except Exception as exc:  # noqa: BLE001 - store must never fail a build
        _log(f'WARN store failed mode={args.mode} key={args.key[:12]}: {exc}')
        for path in (remote_tmp, remote_meta_tmp):
            try:
                if path.exists():
                    path.unlink()
            except OSError:
                pass
    finally:
        try:
            if local_tmp.exists():
                local_tmp.unlink()
        except OSError:
            pass
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='PixelOS kernel output cache')
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_make = sub.add_parser('key-make')
    p_make.add_argument('--build-top', required=True)
    p_make.add_argument('--kernel-src', required=True)
    p_make.add_argument('--kernel-config', required=True)
    p_make.add_argument('--kernel-arch', required=True)
    p_make.add_argument('--image-name', required=True)
    p_make.add_argument('--clang-path', required=True)
    p_make.add_argument('--make-flags', default='')
    p_make.add_argument('--cross-compile', default='')
    p_make.add_argument('--clang-triple', default='')
    p_make.add_argument('--kernel-cc', default='')
    p_make.add_argument('--ext-module-root', default='')
    p_make.add_argument('--ext-modules', default='')
    p_make.add_argument('--kconfig-ext-prefix', default='')
    p_make.add_argument('--afdo-profile', default='')
    p_make.add_argument('--rust-version', default='')
    p_make.add_argument('--build-variant', default='')
    p_make.add_argument('--has-system-modules', action='store_true')

    p_kleaf = sub.add_parser('key-kleaf')
    p_kleaf.add_argument('--build-top', required=True)
    p_kleaf.add_argument('--kernel-path', required=True)
    p_kleaf.add_argument('--kernel-version', required=True)
    p_kleaf.add_argument('--kernel-src', required=True)
    p_kleaf.add_argument('--platform-target', required=True)
    p_kleaf.add_argument('--kernel-arch', required=True)
    p_kleaf.add_argument('--image-name', required=True)
    p_kleaf.add_argument('--bazel-flags', default='')
    p_kleaf.add_argument('--manifest-xml', required=True)
    p_kleaf.add_argument('--build-variant', default='')

    p_rest = sub.add_parser('restore')
    p_rest.add_argument('--mode', choices=('make', 'kleaf'), required=True)
    p_rest.add_argument('--key', required=True)
    p_rest.add_argument('--kernel-out', required=True)
    p_rest.add_argument('--modules-out', default='')
    p_rest.add_argument('--expect-file', action='append', default=[])
    p_rest.add_argument('--require-modules', action='store_true')

    p_store = sub.add_parser('store')
    p_store.add_argument('--mode', choices=('make', 'kleaf'), required=True)
    p_store.add_argument('--key', required=True)
    p_store.add_argument('--kernel-out', required=True)
    p_store.add_argument('--kernel-arch', default='')
    p_store.add_argument('--modules-out', default='')
    p_store.add_argument('--device', default='')

    return parser


def main() -> int:
    args = _build_parser().parse_args()
    if args.cmd == 'key-make':
        return _cmd_key_make(args)
    if args.cmd == 'key-kleaf':
        return _cmd_key_kleaf(args)
    if args.cmd == 'restore':
        return _cmd_restore(args)
    if args.cmd == 'store':
        return _cmd_store(args)
    return 1


if __name__ == '__main__':
    sys.exit(main())
