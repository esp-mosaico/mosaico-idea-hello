cmake_minimum_required(VERSION 3.20)
project(factory_backend LANGUAGES C)
get_filename_component(factory_source "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)
include("${factory_source}/tools/cmake/version.cmake")
factory_resolve_version(factory_version "${factory_source}" "${FACTORY_FALLBACK_VERSION}")

if(NOT ESP_GSP_COMPONENT_DIR AND DEFINED ENV{ESP_GSP_COMPONENT_DIR})
    set(ESP_GSP_COMPONENT_DIR "$ENV{ESP_GSP_COMPONENT_DIR}")
endif()
if(NOT ESP_GSP_COMPONENT_DIR)
    foreach(candidate IN ITEMS
            "${CMAKE_CURRENT_LIST_DIR}/../../../managed_components/espressif__esp-gsp")
        get_filename_component(candidate "${candidate}" ABSOLUTE)
        if(EXISTS "${candidate}/tools/sim_bridge/CMakeLists.txt")
            set(ESP_GSP_COMPONENT_DIR "${candidate}")
            break()
        endif()
    endforeach()
endif()
if(NOT EXISTS "${ESP_GSP_COMPONENT_DIR}/tools/sim_bridge/CMakeLists.txt")
    message(FATAL_ERROR
        "Install espressif/esp-gsp first, or set ESP_GSP_COMPONENT_DIR")
endif()

set(CMAKE_POSITION_INDEPENDENT_CODE ON)
add_subdirectory("${ESP_GSP_COMPONENT_DIR}/tools/sim_bridge" sim_bridge)
foreach(component IN ITEMS mosaico_vision mosaico_interact_input mosaico_activity mosaico_power mosaico_audio)
    add_subdirectory("${factory_source}/components/${component}" "${component}")
endforeach()
gsp_add_backend(factory_backend
    SOURCES ../app_factory.c ../factory_motion.c ../factory_diagnostics.c ../factory_eeprom_profiles.c
        ../factory_locale.c factory_backend_host.c platform_pc.c
    INCLUDE_DIRECTORIES ../include ..
    SCENES ../ui/main.json)
find_package(Threads REQUIRED)
foreach(target IN ITEMS factory_backend factory_backend_module)
    if(TARGET ${target})
        target_compile_definitions(${target} PRIVATE FACTORY_APP_VERSION="${factory_version}")
        target_link_libraries(${target} PRIVATE Threads::Threads mosaico_vision mosaico_interact_input mosaico_activity mosaico_power mosaico_audio_types)
        if(UNIX)
            target_link_libraries(${target} PRIVATE m)
        endif()
    endif()
endforeach()
