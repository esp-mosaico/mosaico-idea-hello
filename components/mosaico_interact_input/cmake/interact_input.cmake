include_guard(GLOBAL)
# Add a private, bounded GPIO probe without changing the shared touch driver.
idf_component_get_property(factory_touch_dir espressif__touch_sensor_lowlevel COMPONENT_DIR)
idf_component_get_property(factory_touch_lib espressif__touch_sensor_lowlevel COMPONENT_LIB)
# A grounded key must not stall the other channel's capacitive scan. Keep the
# override on this target rather than introduce a main/ dependency cycle.
# The measured finger frame reached about 8500 counts, beyond the initial
# 500us bound. 1500us admits that load and still fits six scans in 11ms.
target_compile_definitions(${factory_touch_lib} PRIVATE TOUCH_LOWLEVEL_MAX_MEAS_TIME_US=1500U)
set(factory_touch_original "${factory_touch_dir}/touch_sensor_lowlevel.c")
file(SHA256 "${factory_touch_original}" factory_touch_sha)
if(NOT factory_touch_sha STREQUAL "c69e3f1a44de9bc7d317c8a82b637068fa6ced53f72449dfaa65b1c6d895a2c2")
    message(FATAL_ERROR "Touch source changed; review the private pause/probe/restore lifecycle")
endif()
set(factory_touch_probe "${CMAKE_CURRENT_LIST_DIR}/../factory_touch_probe.inc")
set(factory_touch_tool "${CMAKE_CURRENT_LIST_DIR}/../tools/patch_interact_input.py")
idf_component_get_property(factory_touch_driver_dir esp_driver_touch_sens COMPONENT_DIR)
idf_component_get_property(factory_touch_driver_lib esp_driver_touch_sens COMPONENT_LIB)
set(factory_touch_driver_original "${factory_touch_driver_dir}/common/touch_sens_common.c")
set(factory_touch_driver_generated "${CMAKE_BINARY_DIR}/factory_interact/touch_sens_common.c")
idf_build_get_property(factory_touch_python PYTHON)
execute_process(COMMAND "${factory_touch_python}" "${factory_touch_tool}"
    --source "${factory_touch_original}" --probe "${factory_touch_probe}"
    --output "${CMAKE_BINARY_DIR}/factory_interact/touch_sensor_lowlevel.c"
    --driver-source "${factory_touch_driver_original}" --driver-output "${factory_touch_driver_generated}"
    RESULT_VARIABLE factory_touch_result)
if(NOT factory_touch_result EQUAL 0)
    message(FATAL_ERROR "Cannot prepare bounded mixed-input touch capture")
endif()
get_target_property(factory_touch_sources ${factory_touch_lib} SOURCES)
list(FIND factory_touch_sources "${factory_touch_original}" factory_touch_index)
if(factory_touch_index LESS 0)
    message(FATAL_ERROR "Touch target no longer contains the pinned low-level source")
endif()
list(REMOVE_AT factory_touch_sources ${factory_touch_index})
list(APPEND factory_touch_sources "${CMAKE_BINARY_DIR}/factory_interact/touch_sensor_lowlevel.c")
set_property(TARGET ${factory_touch_lib} PROPERTY SOURCES "${factory_touch_sources}")
get_target_property(factory_touch_driver_sources ${factory_touch_driver_lib} SOURCES)
list(FIND factory_touch_driver_sources "${factory_touch_driver_original}" factory_touch_driver_index)
if(factory_touch_driver_index LESS 0)
    message(FATAL_ERROR "Touch target no longer contains the pinned IDF controller source")
endif()
list(REMOVE_AT factory_touch_driver_sources ${factory_touch_driver_index})
list(APPEND factory_touch_driver_sources "${factory_touch_driver_generated}")
set_property(TARGET ${factory_touch_driver_lib} PROPERTY SOURCES "${factory_touch_driver_sources}")
target_include_directories(${factory_touch_driver_lib} PRIVATE "${factory_touch_driver_dir}/common")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${factory_touch_original}" "${factory_touch_driver_original}" "${factory_touch_tool}"
    "${CMAKE_CURRENT_LIST_DIR}/../factory_touch_cleanup.inc"
    "${CMAKE_CURRENT_LIST_DIR}/../factory_touch_driver.inc")
