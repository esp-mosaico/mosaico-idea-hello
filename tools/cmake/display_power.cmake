# Component-owned integration, also usable from EXTRA_COMPONENT_DIRS.
idf_component_get_property(_factory_component app_display COMPONENT_DIR)
include("${_factory_component}/cmake/display_power.cmake")
