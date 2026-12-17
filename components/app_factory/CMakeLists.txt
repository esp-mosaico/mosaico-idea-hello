set(_ideas "${MOSAICO_VIBE_MODE_ROOT}/vibe-mode/components/app_ideas")
# Reuse only the pinned offline format/transaction core. No Vibe UI, cloud or
# system-update writer is linked into this normal application.
set(_idea_core)
foreach(_source IN ITEMS package store presentation font image integrity)
    list(APPEND _idea_core "${_ideas}/src/ideas_${_source}.c")
endforeach()
idf_component_register(SRCS "app_factory.c" "factory_motion.c" "factory_backend.c"
        "backend/factory_backend_camera.c" "backend/factory_backend_modules.c"
        "backend/factory_backend_activity.c"
        "backend/factory_backend_eeprom.c" "backend/factory_backend_files.c" "backend/factory_backend_idea.c"
        "backend/factory_usb_nand.c"
        "factory_diagnostics.c" "factory_eeprom_profiles.c" "factory_locale.c"
        "factory_idea_save.c" "factory_idea_device.c" "factory_camera_probe.c" ${_idea_core}
    INCLUDE_DIRS "include"
    PRIV_INCLUDE_DIRS "." "idea_save_support" "${_ideas}/private" "${_ideas}/include"
    REQUIRES esp-gsp
    PRIV_REQUIRES app_display mosaico_vision mosaico_audio mosaico_interact_input mosaico_activity mosaico_nand mosaico_power
        esp_mosaico_app_recovery esp-mosaico-bsp mosaico_module_camera mosaico_module_interact mosaico_module_mgr
        nvs_flash esp_timer esp_iris esp_pm esp_driver_gpio esp_driver_i2c esp_mm log
        espressif__cjson espressif__esp_video espressif__esp_cam_sensor
        mbedtls spi_flash app_update bootloader_support esp_app_format esp_rom)
target_compile_definitions(${COMPONENT_LIB} PRIVATE FACTORY_NAND_PERF_BASELINE=$<BOOL:${FACTORY_NAND_PERF_BASELINE}>)
# Preserve the controller, animation and camera producer optimization level.
if(CONFIG_COMPILER_OPTIMIZATION_SIZE)
    target_compile_options(${COMPONENT_LIB} PRIVATE -O2)
    set_source_files_properties(factory_locale.c factory_eeprom_profiles.c factory_diagnostics.c
        factory_idea_save.c factory_idea_device.c ${_idea_core}
        PROPERTIES COMPILE_OPTIONS "-Os")
endif()
include("${MOSAICO_UTILS_ROOT}/mosaico-tools/cmake/gsp_bundle.cmake")
mosaico_gsp_add_ui_bundle(${COMPONENT_LIB} "ui/main.json")
