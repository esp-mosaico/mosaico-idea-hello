option(FACTORY_NAND_PERF_BASELINE "Use the original NAND save path for matched timing" OFF)
idf_component_register(SRCS "factory_storage.c" "factory_storage_volume.c" "factory_storage_cache.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_blockdev
    PRIV_REQUIRES esp-mosaico-bsp esp_driver_spi esp_driver_gpio
        spi_nand_flash joltwallet__littlefs log freertos)
# Both the storage service and its save caller must use the same policy.
target_compile_definitions(${COMPONENT_LIB} PUBLIC
    FACTORY_NAND_PERF_BASELINE=$<BOOL:${FACTORY_NAND_PERF_BASELINE}>)
if(CONFIG_COMPILER_OPTIMIZATION_SIZE)
    target_compile_options(${COMPONENT_LIB} PRIVATE -Os)
endif()
