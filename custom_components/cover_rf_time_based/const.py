"""Constants for Cover RF Time Based."""
DOMAIN = "cover_rf_time_based"

CONF_TRAVELLING_TIME_UP = "travelling_time_up"
CONF_TRAVELLING_TIME_DOWN = "travelling_time_down"
CONF_OPEN_SCRIPT = "open_script_entity_id"
CONF_CLOSE_SCRIPT = "close_script_entity_id"
CONF_STOP_SCRIPT = "stop_script_entity_id"
CONF_COVER_ENTITY = "cover_entity_id"
CONF_SEND_STOP_AT_ENDS = "send_stop_at_ends"
CONF_ALWAYS_CONFIDENT = "always_confident"
CONF_DEVICE_CLASS = "device_class"
CONF_AVAILABILITY_TEMPLATE = "availability_template"

DEFAULT_TRAVEL_TIME = 30
DEFAULT_DEVICE_CLASS = "shutter"

SERVICE_SET_KNOWN_POSITION = "set_known_position"
SERVICE_SET_KNOWN_ACTION = "set_known_action"
ATTR_CONFIDENT = "confident"
ATTR_POSITION_TYPE = "position_type"
ATTR_ACTION = "action"
