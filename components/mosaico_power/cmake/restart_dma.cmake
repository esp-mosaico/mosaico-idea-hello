include_guard(GLOBAL)
# Backport cf9d5f1 only in this project's generated SDK source.
idf_component_get_property(factory_restart_dir esp_system COMPONENT_DIR)
idf_component_get_property(factory_restart_lib esp_system COMPONENT_LIB)
idf_build_get_property(factory_restart_python PYTHON)
set(factory_restart_original "${factory_restart_dir}/port/soc/esp32s31/system_internal.c")
set(factory_restart_tool "${CMAKE_CURRENT_LIST_DIR}/../tools/patch_restart_dma.py")
# Iris finds the S31 reset tail by this SDK-relative suffix. Preserve it on
# the private copy so the DMA backport and Iris reset hook compile together.
set(factory_restart_generated "${CMAKE_BINARY_DIR}/factory_restart/port/soc/esp32s31/system_internal.c")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${factory_restart_original}" "${factory_restart_tool}")
execute_process(COMMAND "${factory_restart_python}" "${factory_restart_tool}"
    --source "${factory_restart_original}" --output "${factory_restart_generated}"
    RESULT_VARIABLE factory_restart_result)
if(NOT factory_restart_result EQUAL 0)
    message(FATAL_ERROR "Cannot generate pinned S31 restart DMA fix")
endif()
get_target_property(factory_restart_sources ${factory_restart_lib} SOURCES)
list(FIND factory_restart_sources "${factory_restart_original}" factory_restart_index)
if(factory_restart_index LESS 0)
    message(FATAL_ERROR "Pinned system target no longer contains its S31 restart source")
endif()
list(REMOVE_AT factory_restart_sources ${factory_restart_index})
list(APPEND factory_restart_sources "${factory_restart_generated}")
set_property(TARGET ${factory_restart_lib} PROPERTY SOURCES "${factory_restart_sources}")
