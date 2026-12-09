include_guard(GLOBAL)
# Apply reviewed RX/IRQ fixes and probe ownership/recovery in a private copy.
idf_component_get_property(factory_i2c_dir esp_driver_i2c COMPONENT_DIR)
idf_component_get_property(factory_i2c_lib esp_driver_i2c COMPONENT_LIB)
idf_build_get_property(factory_i2c_python PYTHON)
set(factory_i2c_original "${factory_i2c_dir}/i2c_master.c")
set(factory_i2c_tool "${CMAKE_CURRENT_LIST_DIR}/../tools/patch_i2c_lifecycle.py")
set(factory_i2c_generated "${CMAKE_BINARY_DIR}/factory_power/i2c_master.c")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${factory_i2c_original}" "${factory_i2c_tool}")
execute_process(COMMAND "${factory_i2c_python}" "${factory_i2c_tool}"
    --source "${factory_i2c_original}" --output "${factory_i2c_generated}"
    RESULT_VARIABLE factory_i2c_result)
if(NOT factory_i2c_result EQUAL 0)
    message(FATAL_ERROR "Cannot generate pinned I2C lifecycle fixes")
endif()
get_target_property(factory_i2c_sources ${factory_i2c_lib} SOURCES)
list(FIND factory_i2c_sources "${factory_i2c_original}" factory_i2c_index)
if(factory_i2c_index LESS 0)
    message(FATAL_ERROR "Pinned I2C target no longer contains its master driver")
endif()
list(REMOVE_AT factory_i2c_sources ${factory_i2c_index})
list(APPEND factory_i2c_sources "${factory_i2c_generated}")
set_property(TARGET ${factory_i2c_lib} PROPERTY SOURCES "${factory_i2c_sources}")
# i2c_private.h lives beside the original source, outside its public includes.
target_include_directories(${factory_i2c_lib} PRIVATE "${factory_i2c_dir}")
