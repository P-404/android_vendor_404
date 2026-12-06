P404_TARGET := p404-$(P404_VERSION)-$(P404_BUILD_DATE)-$(P404_BUILD)-$(P404_BUILD_TYPE)
P404_OTA_PACKAGE := $(PRODUCT_OUT)/$(P404_TARGET).zip
P404_FASTBOOT_PACKAGE := $(PRODUCT_OUT)/$(P404_TARGET)-fastboot.zip

$(P404_OTA_PACKAGE): $(BUILT_TARGET_FILES_PACKAGE) $(OTA_FROM_TARGET_FILES)
	$(call build-ota-package-target,$@, --output_metadata_path $(INTERNAL_OTA_METADATA))
	$(hide) sha256sum $@ | sed "s|$(PRODUCT_OUT)/||" > $@.sha256sum

$(P404_FASTBOOT_PACKAGE): $(BUILT_TARGET_FILES_PACKAGE) $(IMG_FROM_TARGET_FILES)
	$(IMG_FROM_TARGET_FILES) $(BUILT_TARGET_FILES_PACKAGE) $@

.PHONY: bacon fastboot

bacon: $(P404_OTA_PACKAGE)
	@echo -e ""
	@echo -e "  ____            _           _     _  _    ___  _  _   "
	@echo -e " |  _ \ _ __ ___ (_) ___  ___| |_  | || |  / _ \| || |  "
	@echo -e " | |_) | '__/ _ \| |/ _ \/ __| __| | || |_| | | | || |_ "
	@echo -e " |  __/| | | (_) | |  __/ (__| |_  |__   _| |_| |__   _|"
	@echo -e " |_|   |_|  \___// |\___|\___|\__|    |_|  \___/   |_|  "
	@echo -e "               |__/                                     "
	@echo -e ""
	@echo "Package Complete: $(P404_OTA_PACKAGE)"

fastboot: $(P404_FASTBOOT_PACKAGE)
	@echo "Package Complete: $(P404_FASTBOOT_PACKAGE)"
