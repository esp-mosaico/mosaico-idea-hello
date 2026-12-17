cmake_minimum_required(VERSION 3.16)
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/version.cmake")
factory_resolve_version(PROJECT_VER "${CMAKE_CURRENT_LIST_DIR}" "${FACTORY_FALLBACK_VERSION}")
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/dependencies.cmake")
if(NOT SDKCONFIG)
    set(SDKCONFIG "${CMAKE_BINARY_DIR}/sdkconfig")
endif()
if(NOT SDKCONFIG_DEFAULTS)
    set(SDKCONFIG_DEFAULTS "sdkconfig.defaults")
    set(factory_use_application_defaults TRUE)
endif()
# Keep Iris's source profile aligned with this application's USB-only transport.
set(ESP_IRIS_BUILD_PROFILE "usb" CACHE STRING "Iris transport dependency profile" FORCE)
# The pinned IDF does not clear TF-PSA's default RSA-PSS capability with RSA off.
set(TF_PSA_CRYPTO_CONFIG_FILE "${CMAKE_CURRENT_LIST_DIR}/main/factory_psa_config.h"
    CACHE FILEPATH "Application PSA configuration" FORCE)
# Match FACTORY_IDEA_PROJECT so Recovery recognizes saved copies after a move.
if(NOT MOSAICO_APP_PROJECT_ID)
    set(MOSAICO_APP_PROJECT_ID "8a7e3201e54b45bfbf4c661193aef563")
endif()
set(MOSAICO_ESP_IRIS_ROOT "${MOSAICO_UTILS_ROOT}/ESP-Iris")
include("${MOSAICO_UTILS_ROOT}/mosaico-tools/cmake/gsp_compiler.cmake")
list(APPEND EXTRA_COMPONENT_DIRS
    "${MOSAICO_ESP_IRIS_ROOT}/components/esp_iris"
    "${MOSAICO_UTILS_ROOT}/mosaico-tools/components/esp_mosaico_app_recovery"
    "${MOSAICO_UTILS_ROOT}/mosaico-tools/components/esp_mosaico_gsp_bundle"
    "${MOSAICO_UTILS_ROOT}/mosaico-tools/components/esp_mosaico_gsp_iris")
include("${MOSAICO_UTILS_ROOT}/mosaico-tools/cmake/mosaico_idf_project.cmake")
if(factory_use_application_defaults)
    # The framework appends its Recovery defaults. The application-specific
    # bootloader log level must follow them to fit the retained slot.
    list(APPEND SDKCONFIG_DEFAULTS "sdkconfig.application.defaults")
endif()
# Only load main's declared dependency graph; unused ESP-TLS otherwise selects
# TLS and its crypto algorithms even though this application never calls it.
idf_build_set_property(MINIMAL_BUILD ON)
project(hello_mosaico VERSION ${FACTORY_FALLBACK_VERSION})
if(CONFIG_APP_PROJECT_VER_FROM_CONFIG)
    message(FATAL_ERROR "Disable CONFIG_APP_PROJECT_VER_FROM_CONFIG in ${SDKCONFIG}; the application version comes from Git with a CMake fallback")
endif()
# Keep the System Update release aligned with the application descriptor.
set(PROJECT_VERSION "${PROJECT_VER}")
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/littlefs_metadata.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/camera_power.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/camera_dma.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/module_descriptor.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/interact_input.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/display_power.cmake")
idf_component_get_property(factory_power_component mosaico_power COMPONENT_DIR)
include("${factory_power_component}/cmake/power.cmake")
include("${MOSAICO_UTILS_ROOT}/mosaico-tools/cmake/system_update.cmake")

# Register UI resources for native flashing as well as System Update bundles.
esptool_py_flash_to_partition(flash "ui_apps" "${CMAKE_BINARY_DIR}/ui_apps.bin")
add_dependencies(flash gsp-ui-apps-image)
add_dependencies(merge-bin gsp-ui-apps-image)

# Keep generated resources checked; byte budgets are opt-in during bring-up.
idf_build_get_property(factory_build_python PYTHON)
option(FACTORY_ENFORCE_SIZE_BUDGET "Enforce the application's byte budgets" OFF)
set(factory_size_budget_command)
if(FACTORY_ENFORCE_SIZE_BUDGET)
    set(factory_size_budget_command
        COMMAND "${factory_build_python}" "${CMAKE_CURRENT_LIST_DIR}/tools/check_firmware_size.py"
            --build-dir "${CMAKE_BINARY_DIR}"
            --policy "${CMAKE_CURRENT_LIST_DIR}/tools/firmware-size-budget.json"
            --report "${CMAKE_BINARY_DIR}/factory-size-report.json")
endif()
add_custom_target(factory_firmware_size_check ALL
    COMMAND "${factory_build_python}" "${CMAKE_CURRENT_LIST_DIR}/tools/generate_factory_scene.py" --check
    COMMAND "${factory_build_python}" "${CMAKE_CURRENT_LIST_DIR}/tools/generate_idea_presentation.py" --check
    ${factory_size_budget_command}
    DEPENDS "${CMAKE_BINARY_DIR}/ui_apps.bin"
    VERBATIM)
# IDF generates the application through .bin_timestamp. A dependency on the
# existing .bin alone can race that command and inspect the previous image.
add_dependencies(factory_firmware_size_check gen_project_binary)
# The explicit install target does not build ALL targets by itself.
add_dependencies(system-update-bundle factory_firmware_size_check)
