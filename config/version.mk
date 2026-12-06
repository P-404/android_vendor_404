P404_VERSION := cnb
P404_BUILD_TYPE ?= Community
P404_BUILD_DATE := $(shell date -u +%Y%m%d)

P404_DISPLAY_VERSION := P404-$(P404_VERSION)-$(P404_BUILD_DATE)-$(P404_BUILD)-$(P404_BUILD_TYPE)

PRODUCT_SYSTEM_PROPERTIES += \
    ro.p404.version=$(P404_VERSION) \
    ro.p404.display.version=$(P404_DISPLAY_VERSION) \
    ro.p404.device=$(P404_BUILD) \
    ro.p404.releasetype=$(P404_BUILD_TYPE)
