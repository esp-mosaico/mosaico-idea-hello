idf_component_register(SRCS "main.c" "factory_input.c"
    PRIV_REQUIRES app_display app_factory esp_iris esp_mosaico_app_recovery
        esp_mosaico_gsp_bundle esp_mosaico_gsp_iris nvs_flash log esp_timer esp_system freertos)

# Temporary bench instrumentation is never part of a production package.
set(FACTORY_GSP_POINTER_WATCH_SOURCE "" CACHE FILEPATH "External GSP pointer-write diagnosis")
if(FACTORY_GSP_POINTER_WATCH_SOURCE)
    if(NOT EXISTS "${FACTORY_GSP_POINTER_WATCH_SOURCE}")
        message(FATAL_ERROR "GSP pointer diagnostic source is missing")
    endif()
    file(SHA256 "${PROJECT_DIR}/managed_components/espressif__esp-gsp/prebuilt/esp32s31/libesp-gsp.a" factory_gsp_watch_sha)
    if(NOT factory_gsp_watch_sha STREQUAL "88b36818e281a9d80a472f6695d6be6d7fd0d4a85af46373a5eac5edd28a73e0")
        message(FATAL_ERROR "Review GSP private pointer-watch ABI before diagnosing another prebuilt")
    endif()
    target_sources(${COMPONENT_LIB} PRIVATE "${FACTORY_GSP_POINTER_WATCH_SOURCE}")
    target_link_libraries(${COMPONENT_LIB} INTERFACE
        "-Wl,--wrap=gsp_esp_lcd_display_register"
        "-Wl,--wrap=gsp_esp_lcd_display_unregister"
        "-Wl,--wrap=esp_display_presenter_rebind_producer"
        "-Wl,--wrap=factory_diagnostics_register"
        "-u __wrap_gsp_esp_lcd_display_register"
        "-u __wrap_gsp_esp_lcd_display_unregister"
        "-u __wrap_esp_display_presenter_rebind_producer"
        "-u __wrap_factory_diagnostics_register")
endif()
