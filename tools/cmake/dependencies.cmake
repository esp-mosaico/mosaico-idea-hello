# External dependencies stay outside the application repository.
get_filename_component(_factory_root "${CMAKE_CURRENT_LIST_DIR}/../.." ABSOLUTE)
if(NOT ESP_MOSAICO_VIBE AND DEFINED ENV{ESP_MOSAICO_VIBE})
    set(ESP_MOSAICO_VIBE "$ENV{ESP_MOSAICO_VIBE}")
endif()
if(NOT ESP_MOSAICO_VIBE)
    foreach(_candidate IN ITEMS
            "${_factory_root}/../.."
            "${_factory_root}/../../src/esp-mosaico-vibe"
            "${_factory_root}/../esp-mosaico-vibe")
        if(EXISTS "${_candidate}/submodule/esp-mosaico-utils/mosaico-tools/cmake/gsp_compiler.cmake")
            get_filename_component(ESP_MOSAICO_VIBE "${_candidate}" ABSOLUTE)
            break()
        endif()
    endforeach()
endif()
if(NOT MOSAICO_UTILS_ROOT)
    if(DEFINED ENV{MOSAICO_UTILS_ROOT} AND NOT "$ENV{MOSAICO_UTILS_ROOT}" STREQUAL "")
        set(MOSAICO_UTILS_ROOT "$ENV{MOSAICO_UTILS_ROOT}")
    elseif(ESP_MOSAICO_VIBE)
        set(MOSAICO_UTILS_ROOT "${ESP_MOSAICO_VIBE}/submodule/esp-mosaico-utils")
    endif()
endif()
if(NOT MOSAICO_BSP_ROOT)
    if(DEFINED ENV{MOSAICO_BSP_ROOT} AND NOT "$ENV{MOSAICO_BSP_ROOT}" STREQUAL "")
        set(MOSAICO_BSP_ROOT "$ENV{MOSAICO_BSP_ROOT}")
    elseif(ESP_MOSAICO_VIBE)
        set(MOSAICO_BSP_ROOT "${ESP_MOSAICO_VIBE}/submodule/esp-mosaico-bsp")
    endif()
endif()
if(NOT EXISTS "${MOSAICO_UTILS_ROOT}/mosaico-tools/cmake/mosaico_idf_project.cmake"
        OR NOT EXISTS "${MOSAICO_UTILS_ROOT}/vibe-mode/components/app_ideas/src/ideas_store.c")
    message(FATAL_ERROR
        "Set MOSAICO_UTILS_ROOT to the pinned Vibe Mode source checkout "
        "with the Tools and IDEA core. See docs/build.md.")
endif()
if(NOT EXISTS "${MOSAICO_BSP_ROOT}/components/esp-mosaico-bsp/idf_component.yml"
        OR NOT EXISTS "${MOSAICO_BSP_ROOT}/components/espressif__spi_nand_flash/include/mosaico_nand_extension.h")
    message(FATAL_ERROR
        "Set MOSAICO_BSP_ROOT to the pinned BSP checkout with its Mosaico NAND driver. "
        "The older Vibe submodule is not sufficient. See docs/build.md.")
endif()
get_filename_component(MOSAICO_UTILS_ROOT "${MOSAICO_UTILS_ROOT}" ABSOLUTE)
get_filename_component(MOSAICO_BSP_ROOT "${MOSAICO_BSP_ROOT}" ABSOLUTE)
# The IDF component manager expands these in main/idf_component.yml.
set(ENV{MOSAICO_UTILS_ROOT} "${MOSAICO_UTILS_ROOT}")
set(ENV{MOSAICO_BSP_ROOT} "${MOSAICO_BSP_ROOT}")
if(ESP_MOSAICO_VIBE)
    set(ENV{ESP_MOSAICO_VIBE} "${ESP_MOSAICO_VIBE}")
endif()
