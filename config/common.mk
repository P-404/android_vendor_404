PRODUCT_BRAND ?= Project-404

# Signing
ifneq ($(wildcard certs/releasekey.x509.pem),)
PRODUCT_DEFAULT_DEV_CERTIFICATE := certs/releasekey
PRODUCT_MAINLINE_BLUETOOTH_SEPOLICY_DEV_CERTIFICATES := $(dir $(PRODUCT_DEFAULT_DEV_CERTIFICATE))
PRODUCT_CERTIFICATE_OVERRIDES += Bluetooth:com.android.bluetooth.certificate.p404
endif

$(call inherit-product, $(SRC_TARGET_DIR)/product/updatable_apex.mk)

PRODUCT_SOURCE_ROOT_DIRS += -prebuilts/misc/protobuf_vendorcompat

# Bootanimation
TARGET_BOOT_ANIMATION_RES ?= 1080
ifeq ($(filter 720 1080 1440,$(TARGET_BOOT_ANIMATION_RES)),)
    $(warning "Project 404: Unsupported TARGET_BOOT_ANIMATION_RES, forcing 1080p")
    TARGET_BOOT_ANIMATION_RES := 1080
endif
PRODUCT_COPY_FILES += \
    vendor/404/prebuilt/bootanimation/$(TARGET_BOOT_ANIMATION_RES).zip:$(TARGET_COPY_OUT_PRODUCT)/media/bootanimation.zip

# ADB
ifeq ($(TARGET_BUILD_VARIANT),user)
PRODUCT_SYSTEM_DEFAULT_PROPERTIES += \
    ro.adb.secure=1 \
    persist.sys.strictmode.disable=true
endif

PRODUCT_PRODUCT_PROPERTIES += \
    ro.boot.vendor.overlay.theme=com.android.internal.systemui.navbar.gestural \
    persist.sys.disable_rescue=true

PRODUCT_SYSTEM_EXT_PROPERTIES += \
    persist.arm64.memtag.system_server=off

# HIDL
DEVICE_FRAMEWORK_COMPATIBILITY_MATRIX_FILE += \
    vendor/404/config/vendor_framework_compatibility_matrix.xml

PRODUCT_PACKAGES += \
    android.hidl.base@1.0 \
    android.hidl.base@1.0.vendor \
    android.hidl.manager@1.0 \
    android.hidl.manager@1.0.vendor \
    android.frameworks.sensorservice@1.0.vendor \
    libwpa_client

# Qualcomm
$(call inherit-product-if-exists, device/qcom/common/common.mk)

PRODUCT_PACKAGES += \
    libqti_vndfwk_detect \
    libqti_vndfwk_detect.vendor \
    libqti_vndfwk_detect_system \
    libqti_vndfwk_detect_vendor \
    libvndfwk_detect_jni.qti \
    libvndfwk_detect_jni.qti.vendor \
    libvndfwk_detect_jni.qti_system \
    libvndfwk_detect_jni.qti_vendor

# Telephony
$(call inherit-product, vendor/404/config/telephony.mk)

# One-handed mode
PRODUCT_PRODUCT_PROPERTIES += \
    ro.support_one_handed_mode?=true

# TextClassifier
PRODUCT_PACKAGES += \
    libtextclassifier_annotator_en_model \
    libtextclassifier_annotator_universal_model \
    libtextclassifier_actions_suggestions_universal_model \
    libtextclassifier_lang_id_model

# Paranoid Sense
PRODUCT_PACKAGES += \
    ParanoidSense

PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.biometrics.face.xml:$(TARGET_COPY_OUT_SYSTEM)/etc/permissions/android.hardware.biometrics.face.xml

PRODUCT_SYSTEM_EXT_PROPERTIES += \
    ro.face.sense_service=$(TARGET_SUPPORTS_64_BIT_APPS)

# Inherit art options
include vendor/404/config/art.mk

PRODUCT_SYSTEM_EXT_PROPERTIES += \
    dalvik.vm.dex2oat64.enabled=true

PRODUCT_PROPERTY_OVERRIDES += \
    dalvik.vm.systemuicompilerfilter=speed

# Java optimizations
PRODUCT_MINIMIZE_JAVA_DEBUG_INFO := true
SYSTEM_OPTIMIZE_JAVA := true
SYSTEMUI_OPTIMIZE_JAVA := true

# Disable the package cache on boot
PRODUCT_SYSTEM_EXT_PROPERTIES += \
    pm.boot.disable_package_cache=true

# SurfaceFlinger
PRODUCT_SYSTEM_EXT_PROPERTIES += \
    debug.sf.frame_rate_multiple_threshold=60 \
    ro.surface_flinger.enable_frame_rate_override=false

# EGL blob cache
PRODUCT_SYSTEM_EXT_PROPERTIES += \
    ro.egl.blobcache.multifile=true \
    ro.egl.blobcache.multifile_limit=33554432

# Credential manager
PRODUCT_PACKAGES += \
    android.software.credentials.prebuilt.xml

# Stopped-state defaults for preinstalled packages
PRODUCT_PACKAGES += \
    initial-package-stopped-states-aosp.xml

# Camera
PRODUCT_PACKAGES += \
    Aperture

# Tools
PRODUCT_PACKAGES += \
    curl \
    fsck.exfat \
    mkfs.exfat

PRODUCT_PACKAGES += \
    e2fsck.recovery \
    resize2fs.recovery \
    tune2fs.recovery

# Protobuf vendor compat
PRODUCT_PACKAGES += \
    libprotobuf-cpp-full-3.9.1-vendorcompat \
    libprotobuf-cpp-lite-3.9.1-vendorcompat

# Dexpreopt
DONT_DEXPREOPT_PREBUILTS := true

# Permissions
PRODUCT_COPY_FILES += \
    vendor/404/config/permissions/default_permissions_com.google.android.deskclock.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/default-permissions/default_permissions_com.google.android.deskclock.xml \
    vendor/404/config/permissions/default_permissions_com.android.systemui.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/default-permissions/default_permissions_com.android.systemui.xml \
    vendor/404/config/permissions/privapp-permissions-hotword.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/permissions/privapp-permissions-hotword.xml \
    vendor/404/config/permissions/org.lineageos.health.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/permissions/org.lineageos.health.xml \
    vendor/404/config/permissions/privapp-permissions-p404-product.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/permissions/privapp-permissions-p404-product.xml

PRODUCT_SYSTEM_EXT_PROPERTIES += \
    ro.control_privapp_permissions?=log

# GMS
ifneq ($(TARGET_NO_GAPPS),true)
$(call inherit-product, vendor/gms/products/gms.mk)
endif

# Wallpapers
PRODUCT_PACKAGES += \
    Covers

# Lockscreen clocks
$(call inherit-product-if-exists, packages/apps/SystemUIClocks/clocks.mk)

# Certified props for PIF
$(call inherit-product-if-exists, vendor/gms_spoof/config.mk)

PRODUCT_PRODUCT_PROPERTIES += \
    remote_provisioning.enable_rkpd=true \
    remote_provisioning.hostname=remoteprovisioning.googleapis.com

# ThemePicker
PRODUCT_PACKAGES += \
    ThemePicker

# Common overlays
include vendor/overlays/404/packages.mk
PRODUCT_PACKAGE_OVERLAYS += vendor/overlays/404/overlay

# Fonts
include vendor/overlays/404/fonts.mk

include vendor/404/config/version.mk
