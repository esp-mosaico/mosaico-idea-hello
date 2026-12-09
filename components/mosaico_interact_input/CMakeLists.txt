if(ESP_PLATFORM)
    idf_component_register(SRCS "factory_interact_input.c" "factory_interact_input_hw.c"
        INCLUDE_DIRS "include"
        PRIV_REQUIRES esp-mosaico-bsp esp_driver_gpio esp_timer esp_rom
            espressif__touch_sensor_lowlevel)
    if(CONFIG_COMPILER_OPTIMIZATION_SIZE)
        target_compile_options(${COMPONENT_LIB} PRIVATE -O2)
    endif()
else()
    # Hardware capture is replaced by injected samples in native consumers.
    add_library(mosaico_interact_input STATIC factory_interact_input.c)
    set_target_properties(mosaico_interact_input PROPERTIES POSITION_INDEPENDENT_CODE ON)
    target_include_directories(mosaico_interact_input PUBLIC include)
    target_compile_features(mosaico_interact_input PUBLIC c_std_11)
endif()
