# Disable EAP Proxy because it depends on proprietary headers
# and breaks WPA Supplicant compilation.
DISABLE_EAP_PROXY := true

ifeq ($(TARGET_CPU_VARIANT),cortex-a510)
    DEX2OAT_TARGET_CPU_VARIANT := cortex-a76
    DEX2OAT_TARGET_CPU_VARIANT_RUNTIME := cortex-a76
endif

ifeq ($(call is-board-platform-in-list,$(QCOM_BOARD_PLATFORMS)),true)
include device/qcom/common/BoardConfigQcom.mk
endif

-include device/404/sepolicy/sepolicy.mk

include vendor/404/config/BoardConfigKernel.mk
include vendor/404/config/BoardConfigSoong.mk

-include vendor/gms/products/board.mk
