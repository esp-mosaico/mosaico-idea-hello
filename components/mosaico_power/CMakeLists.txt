if(ESP_PLATFORM)
    idf_component_register(SRCS "factory_system.c" "factory_power.c" "factory_feedback.c"
        INCLUDE_DIRS "include"
        REQUIRES esp-gsp
        PRIV_REQUIRES esp-mosaico-bsp esp_driver_gpio esp_driver_i2c esp_mm
            esp_pm esp_timer esp_hw_support esp_system nvs_flash esp_tinyusb)
    if(CONFIG_COMPILER_OPTIMIZATION_SIZE)
        target_compile_options(${COMPONENT_LIB} PRIVATE -O2)
        set_source_files_properties(factory_system.c factory_power.c PROPERTIES COMPILE_OPTIONS "-Os")
    endif()
else()
    # Native builds share the exact key, USB and preference policies.
    add_library(mosaico_power STATIC factory_system.c factory_feedback.c)
    set_target_properties(mosaico_power PROPERTIES POSITION_INDEPENDENT_CODE ON)
    target_include_directories(mosaico_power PUBLIC include)
    target_compile_features(mosaico_power PUBLIC c_std_11)
endif()
