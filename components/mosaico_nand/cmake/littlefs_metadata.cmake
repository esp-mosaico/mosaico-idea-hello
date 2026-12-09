include_guard(GLOBAL)
# Compile the private extension without editing managed_components or upstream APIs.
idf_component_get_property(factory_lfs_dir joltwallet__littlefs COMPONENT_DIR)
idf_component_get_property(factory_lfs_lib joltwallet__littlefs COMPONENT_LIB)
idf_build_get_property(factory_lfs_python PYTHON)
set(factory_lfs_original "${factory_lfs_dir}/src/littlefs/lfs.c")
set(factory_lfs_extension "${CMAKE_CURRENT_LIST_DIR}/../factory_lfs_usage.inc")
set(factory_lfs_tool "${CMAKE_CURRENT_LIST_DIR}/../tools/extend_littlefs.py")
set(factory_lfs_generated "${CMAKE_BINARY_DIR}/factory_littlefs/lfs.c")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${factory_lfs_original}" "${factory_lfs_extension}" "${factory_lfs_tool}")
execute_process(COMMAND "${factory_lfs_python}" "${factory_lfs_tool}"
    --source "${factory_lfs_original}" --extension "${factory_lfs_extension}"
    --output "${factory_lfs_generated}"
    RESULT_VARIABLE factory_lfs_result)
if(NOT factory_lfs_result EQUAL 0)
    message(FATAL_ERROR "Cannot generate pinned LittleFS metadata statistic")
endif()
get_target_property(factory_lfs_sources ${factory_lfs_lib} SOURCES)
list(FIND factory_lfs_sources "${factory_lfs_original}" factory_lfs_index)
if(factory_lfs_index LESS 0)
    message(FATAL_ERROR "Pinned LittleFS target no longer contains the expected lfs.c")
endif()
list(REMOVE_AT factory_lfs_sources ${factory_lfs_index})
list(APPEND factory_lfs_sources "${factory_lfs_generated}")
set_property(TARGET ${factory_lfs_lib} PROPERTY SOURCES "${factory_lfs_sources}")
target_include_directories(${factory_lfs_lib} PRIVATE "${factory_lfs_dir}/src/littlefs")
set_source_files_properties("${factory_lfs_generated}" TARGET_DIRECTORY ${factory_lfs_lib}
    PROPERTIES COMPILE_FLAGS "-DLFS_CONFIG=lfs_config.h -DESP_LITTLEFS_RAW_API")
