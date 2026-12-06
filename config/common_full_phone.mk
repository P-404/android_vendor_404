$(call inherit-product, vendor/404/config/common_mobile.mk)

PRODUCT_PRODUCT_PROPERTIES += \
    ro.support_one_handed_mode?=true

$(call inherit-product, vendor/404/config/telephony.mk)
