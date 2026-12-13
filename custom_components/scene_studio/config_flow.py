# Modified by firepinn (2026): options flow with the experimental switch for gradients on WLED strips.

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback

from .const import CONF_WLED_GRADIENTS, DOMAIN, NAME

OPTIONS_SCHEMA = vol.Schema({
    vol.Optional(CONF_WLED_GRADIENTS, default=False): bool,
})


class DomainConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, dummy):
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        return self.async_create_entry(
            title=NAME,
            data={},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return OptionsFlowHandler()


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Options of the integration. They are read when used, so a change needs no reload."""

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(OPTIONS_SCHEMA, self.config_entry.options),
        )
