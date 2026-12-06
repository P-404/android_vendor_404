function __print_p404_functions_help() {
cat <<HELP
Additional Project 404 functions:
- breakfast:       Setup the build environment, but only list
                   devices we support.
- brunch:          Sets up build environment using breakfast(),
                   and then compiles using mka bacon.
- eat:             Sideloads the latest package to a device in recovery.
- cout:            Changes directory to out.
HELP
}

function check_product()
{
    local T=$(gettop)
    if [ ! "$T" ]; then
        echo "Couldn't locate the top of the tree. Try setting TOP." >&2
        return
    fi
    if (echo -n $1 | grep -q -e "^p404_") ; then
        P404_BUILD=$(echo -n $1 | sed -e 's/^p404_//g')
    else
        P404_BUILD=
    fi
    export P404_BUILD

        TARGET_PRODUCT=$1 \
        TARGET_RELEASE=$2 \
        TARGET_BUILD_VARIANT= \
        TARGET_BUILD_TYPE= \
        TARGET_BUILD_APPS= \
        _get_build_var_cached TARGET_DEVICE > /dev/null
}

function breakfast()
{
    local target=$1
    local variant=$2
    source ${ANDROID_BUILD_TOP}/vendor/404/vars/aosp_target_release

    if [ $# -eq 0 ]; then
        lunch
    elif [[ "$target" =~ -(user|userdebug|eng)$ ]]; then
        lunch $target
    else
        lunch p404_$target-$aosp_target_release-${variant:-userdebug}
    fi
}

alias bib=breakfast

function brunch()
{
    breakfast $* && m bacon
}

function eat()
{
    local ZIPPATH=$(ls -tr "$OUT"/p404-*.zip 2>/dev/null | tail -1)
    if [ ! -f "$ZIPPATH" ]; then
        echo "Nothing to eat"
        return 1
    fi
    echo "Waiting for device..."
    adb wait-for-device-recovery
    if adb shell getprop ro.p404.device | grep -q "$P404_BUILD"; then
        adb reboot sideload-auto-reboot
        adb wait-for-sideload
        adb sideload $ZIPPATH
    else
        echo "The connected device does not appear to be $P404_BUILD, run away!"
        return 1
    fi
}

function cout()
{
    cd "${OUT:?Could not locate out directory. Try setting OUT.}"
}

export LLVM_AOSP_PREBUILTS_VERSION=$(build/soong/scripts/get_clang_version.py)
export RUST_AOSP_PREBUILTS_VERSION=$(grep 'RustDefaultVersion =' build/soong/rust/config/global.go | awk -F '"' '{print $2}')
export SKIP_ABI_CHECKS=true
export RELAX_USES_LIBRARY_CHECK=true
