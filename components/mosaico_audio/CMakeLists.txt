if(ESP_PLATFORM)
    idf_component_register(SRCS "factory_audio.c"
        INCLUDE_DIRS "include"
        PRIV_REQUIRES esp-mosaico-bsp esp_codec_dev log)
    if(CONFIG_COMPILER_OPTIMIZATION_SIZE)
        target_compile_options(${COMPONENT_LIB} PRIVATE -Os)
    endif()
else()
    # Native backends model audio themselves and only share the public state.
    add_library(mosaico_audio_types INTERFACE)
    target_include_directories(mosaico_audio_types INTERFACE include)
endif()
