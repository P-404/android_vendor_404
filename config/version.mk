P404_VERSION := Chikara
P404_BUILD ?= $(TARGET_PRODUCT:p404_%=%)
P404_BUILD_TYPE ?= Community
# The build's date (UTC YYYYMMDD-HHMM) is filled in when build.prop is written, from
# BUILD_DATETIME_FILE, and in the package's name when it's made (bacon.mk): a date taken here
# would change the product config, and so make Soong and Kati analyse everything again, each day.
P404_DISPLAY_VERSION := P404-$(P404_VERSION)-{CUSTOM_BUILD_DATE}-$(P404_BUILD)-$(P404_BUILD_TYPE)

PRODUCT_SYSTEM_PROPERTIES += \
    ro.p404.version=$(P404_VERSION) \
    ro.p404.display.version=$(P404_DISPLAY_VERSION) \
    ro.p404.device=$(P404_BUILD) \
    ro.p404.releasetype=$(P404_BUILD_TYPE)
