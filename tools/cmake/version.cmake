set(FACTORY_FALLBACK_VERSION "0.1.4")

# Do not inherit the version of a containing workspace for exported sources.
function(factory_resolve_version output source_dir fallback)
    set(version "${fallback}")
    find_package(Git QUIET)
    if(GIT_FOUND AND EXISTS "${source_dir}/.git")
        execute_process(COMMAND "${GIT_EXECUTABLE}" describe --tags
                --match "v[0-9]*" --match "[0-9]*"
            WORKING_DIRECTORY "${source_dir}"
            RESULT_VARIABLE result OUTPUT_VARIABLE description
            OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
        if(result EQUAL 0 AND description MATCHES "^v?([0-9]+\\.[0-9]+\\.[0-9]+)(-[0-9]+-g[0-9a-f]+)?$")
            set(tag_version "${CMAKE_MATCH_1}")
            # A pending source release must not inherit the previous release tag.
            if(NOT tag_version VERSION_LESS fallback)
                string(REGEX REPLACE "^v([0-9])" "\\1" version "${description}")
            endif()
        endif()
        # Track commits, branch switches and tag changes, including linked
        # worktrees. Working-tree changes do not add a --dirty suffix.
        if(NOT CMAKE_SCRIPT_MODE_FILE)
            foreach(git_path IN ITEMS HEAD refs packed-refs)
                execute_process(COMMAND "${GIT_EXECUTABLE}" rev-parse --git-path "${git_path}"
                    WORKING_DIRECTORY "${source_dir}" OUTPUT_VARIABLE path
                    OUTPUT_STRIP_TRAILING_WHITESPACE)
                get_filename_component(path "${path}" ABSOLUTE BASE_DIR "${source_dir}")
                if(IS_DIRECTORY "${path}")
                    file(GLOB_RECURSE refs CONFIGURE_DEPENDS "${path}/*")
                    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${refs})
                else()
                    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${path}")
                endif()
            endforeach()
        endif()
    endif()
    set(${output} "${version}" PARENT_SCOPE)
endfunction()
