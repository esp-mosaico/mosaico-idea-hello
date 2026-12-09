# Component-owned integration, also usable from EXTRA_COMPONENT_DIRS.
idf_component_get_property(_factory_component mosaico_interact_input COMPONENT_DIR)
include("${_factory_component}/cmake/interact_input.cmake")
