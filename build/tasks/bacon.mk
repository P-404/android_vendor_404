# The packages are made under fixed names, then linked to their dated ones (the date as in
# ro.p404.display.version, from BUILD_DATETIME_FILE when the recipe runs: see version.mk).
P404_PACKAGE_DIR := $(call intermediates-dir-for,PACKAGING,p404_package)
P404_OTA_PACKAGE := $(P404_PACKAGE_DIR)/p404-ota.zip
P404_FASTBOOT_PACKAGE := $(P404_PACKAGE_DIR)/p404-fastboot.zip
P404_TARGET = p404-$(P404_VERSION)-$$(date -u -d @$(BUILD_DATETIME_FROM_FILE) +%Y%m%d-%H%M)-$(P404_BUILD)-$(P404_BUILD_TYPE)

# rm first: the dated links of earlier builds must keep their own file.
$(P404_OTA_PACKAGE): $(BUILT_TARGET_FILES_PACKAGE) $(OTA_FROM_TARGET_FILES)
	$(hide) rm -f $@ && mkdir -p $(dir $@)
	$(call build-ota-package-target,$@, --output_metadata_path $(INTERNAL_OTA_METADATA))

$(P404_FASTBOOT_PACKAGE): $(BUILT_TARGET_FILES_PACKAGE) $(IMG_FROM_TARGET_FILES)
	$(hide) rm -f $@ && mkdir -p $(dir $@)
	$(IMG_FROM_TARGET_FILES) $(BUILT_TARGET_FILES_PACKAGE) $@

.PHONY: bacon fastboot

bacon: $(P404_OTA_PACKAGE)
	$(hide) name=$(P404_TARGET).zip; \
	  ln -f $(P404_OTA_PACKAGE) $(PRODUCT_OUT)/$$name && \
	  (cd $(PRODUCT_OUT) && sha256sum $$name > $$name.sha256sum)
	@echo -e ""
	@echo -e "  ____            _           _     _  _    ___  _  _   "
	@echo -e " |  _ \ _ __ ___ (_) ___  ___| |_  | || |  / _ \| || |  "
	@echo -e " | |_) | '__/ _ \| |/ _ \/ __| __| | || |_| | | | || |_ "
	@echo -e " |  __/| | | (_) | |  __/ (__| |_  |__   _| |_| |__   _|"
	@echo -e " |_|   |_|  \___// |\___|\___|\__|    |_|  \___/   |_|  "
	@echo -e "               |__/                                     "
	@echo -e ""
	@echo "Package Complete: $(PRODUCT_OUT)/$(P404_TARGET).zip"

fastboot: $(P404_FASTBOOT_PACKAGE)
	$(hide) name=$(P404_TARGET)-fastboot.zip; \
	  ln -f $(P404_FASTBOOT_PACKAGE) $(PRODUCT_OUT)/$$name && \
	  echo "Package Complete: $(PRODUCT_OUT)/$$name"
