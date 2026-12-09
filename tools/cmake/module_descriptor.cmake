# Keep descriptor recovery local to this project and require the reviewed BSP.
idf_component_get_property(factory_descriptor_dir mosaico_module_mgr COMPONENT_DIR)
idf_component_get_property(factory_descriptor_lib mosaico_module_mgr COMPONENT_LIB)
idf_build_get_property(factory_descriptor_python PYTHON)
set(factory_descriptor_original "${factory_descriptor_dir}/mosaico_module_mgr.c")
set(factory_descriptor_tool "${CMAKE_CURRENT_LIST_DIR}/../patch_module_descriptor.py")
set(factory_descriptor_generated "${CMAKE_BINARY_DIR}/factory_camera/mosaico_module_mgr.c")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${factory_descriptor_original}" "${factory_descriptor_tool}")
execute_process(COMMAND "${factory_descriptor_python}" "${factory_descriptor_tool}"
    --source "${factory_descriptor_original}" --output "${factory_descriptor_generated}"
    RESULT_VARIABLE factory_descriptor_result)
if(NOT factory_descriptor_result EQUAL 0)
    message(FATAL_ERROR "Cannot generate pinned module descriptor recheck")
endif()
get_target_property(factory_descriptor_sources ${factory_descriptor_lib} SOURCES)
list(FIND factory_descriptor_sources "${factory_descriptor_original}" factory_descriptor_index)
if(factory_descriptor_index LESS 0)
    message(FATAL_ERROR "Pinned module target no longer contains its descriptor reader")
endif()
list(REMOVE_AT factory_descriptor_sources ${factory_descriptor_index})
list(APPEND factory_descriptor_sources "${factory_descriptor_generated}")
set_property(TARGET ${factory_descriptor_lib} PROPERTY SOURCES "${factory_descriptor_sources}")
