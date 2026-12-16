# Setup SOONG_CONFIG_* vars to export the vars listed below.
# Documentation here:
# https://github.com/LineageOS/android_build_soong/commit/8328367c44085b948c003116c0ed74a047237a69

PATH_OVERRIDE_SOONG := $(shell echo $(TOOLS_PATH_OVERRIDE))

# Add variables that we wish to make available to soong here.
EXPORT_TO_SOONG := \
    KERNEL_ARCH \
    KERNEL_BUILD_OUT_PREFIX \
    KERNEL_CROSS_COMPILE \
    KERNEL_MAKE_CMD \
    KERNEL_MAKE_FLAGS \
    KERNEL_PATH \
    PATH_OVERRIDE_SOONG \
    TARGET_KERNEL_CONFIG \
    TARGET_KERNEL_SOURCE \
    TARGET_KERNEL_PLATFORM_TARGET \
    TARGET_MAX_PAGE_SIZE_SUPPORTED \
    TARGET_PREBUILT_KERNEL_HEADERS

SOONG_CONFIG_NAMESPACES += p404VarsPlugin

SOONG_CONFIG_p404VarsPlugin :=

define addVar
  SOONG_CONFIG_p404VarsPlugin += $(1)
  SOONG_CONFIG_p404VarsPlugin_$(1) := $($1)
endef

$(foreach v,$(EXPORT_TO_SOONG),$(eval $(call addVar,$(v))))

# Lineage Health
TARGET_HEALTH_CHARGING_CONTROL_SUPPORTS_BYPASS ?= true
TARGET_HEALTH_CHARGING_CONTROL_SUPPORTS_DEADLINE ?= false
TARGET_HEALTH_CHARGING_CONTROL_SUPPORTS_LIMIT ?= false
TARGET_HEALTH_CHARGING_CONTROL_SUPPORTS_TOGGLE ?= true

$(call soong_config_set_if_exist,lineage_health,charging_control_charging_path,$(TARGET_HEALTH_CHARGING_CONTROL_CHARGING_PATH))
$(call soong_config_set_if_exist,lineage_health,charging_control_charging_enabled,$(TARGET_HEALTH_CHARGING_CONTROL_CHARGING_ENABLED))
$(call soong_config_set_if_exist,lineage_health,charging_control_charging_disabled,$(TARGET_HEALTH_CHARGING_CONTROL_CHARGING_DISABLED))
$(call soong_config_set_if_exist,lineage_health,charging_control_deadline_path,$(TARGET_HEALTH_CHARGING_CONTROL_DEADLINE_PATH))
$(call soong_config_set_if_exist,lineage_health,charging_control_limit_start_path,$(TARGET_HEALTH_CHARGING_CONTROL_LIMIT_START_PATH))
$(call soong_config_set_if_exist,lineage_health,charging_control_limit_stop_path,$(TARGET_HEALTH_CHARGING_CONTROL_LIMIT_STOP_PATH))
$(call soong_config_set_bool,lineage_health,charging_control_supports_bypass,$(TARGET_HEALTH_CHARGING_CONTROL_SUPPORTS_BYPASS))
$(call soong_config_set_bool,lineage_health,charging_control_supports_deadline,$(TARGET_HEALTH_CHARGING_CONTROL_SUPPORTS_DEADLINE))
$(call soong_config_set_bool,lineage_health,charging_control_supports_limit,$(TARGET_HEALTH_CHARGING_CONTROL_SUPPORTS_LIMIT))
$(call soong_config_set_bool,lineage_health,charging_control_supports_toggle,$(TARGET_HEALTH_CHARGING_CONTROL_SUPPORTS_TOGGLE))
$(call soong_config_set_if_exist,lineage_health,fast_charge_node,$(TARGET_HEALTH_FAST_CHARGE_NODE))
$(call soong_config_set_if_exist,lineage_health,fast_charge_value_none,$(TARGET_HEALTH_FAST_CHARGE_VALUE_NONE))
$(call soong_config_set_if_exist,lineage_health,fast_charge_value_fast_charge,$(TARGET_HEALTH_FAST_CHARGE_VALUE_FAST_CHARGE))
$(call soong_config_set_if_exist,lineage_health,fast_charge_value_super_fast_charge,$(TARGET_HEALTH_FAST_CHARGE_VALUE_SUPER_FAST_CHARGE))

# SurfaceFlinger
$(call soong_config_set_if_exist,surfaceflinger,udfps_lib,$(filter-out surfaceflinger_udfps_lib,$(TARGET_SURFACEFLINGER_UDFPS_LIB)))

# Qualcomm variables
SOONG_CONFIG_NAMESPACES += aosp_vs_qva
SOONG_CONFIG_aosp_vs_qva += aosp_or_qva
SOONG_CONFIG_aosp_vs_qva_aosp_or_qva := qva

SOONG_CONFIG_NAMESPACES += p404GlobalVars
SOONG_CONFIG_p404GlobalVars += powershare_node
SOONG_CONFIG_p404GlobalVars_powershare_node := $(TARGET_POWERSHARE_NODE)
SOONG_CONFIG_p404GlobalVars += target_camera_package_name
SOONG_CONFIG_p404GlobalVars_target_camera_package_name := $(TARGET_CAMERA_PACKAGE_NAME)

# Camera service extension (torch strength)
TARGET_CAMERA_SERVICE_EXT_LIB ?= libcameraservice_ext_lib
SOONG_CONFIG_p404GlobalVars += target_libcameraservice_ext_lib
SOONG_CONFIG_p404GlobalVars_target_libcameraservice_ext_lib := $(TARGET_CAMERA_SERVICE_EXT_LIB)

# Vendor init extension
TARGET_INIT_VENDOR_LIB ?= vendor_init
SOONG_CONFIG_p404GlobalVars += target_init_vendor_lib
SOONG_CONFIG_p404GlobalVars_target_init_vendor_lib := $(TARGET_INIT_VENDOR_LIB)
