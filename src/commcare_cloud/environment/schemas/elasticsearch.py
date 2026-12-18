import jsonobject


class ElasticsearchConfig(jsonobject.JsonObject):
    _allow_dynamic_properties = False

    settings = jsonobject.ObjectProperty(lambda: SettingsByIndexConfig)


def es_settings_property():
    return jsonobject.ObjectProperty(lambda: SettingsConfig)


class SettingsByIndexConfig(jsonobject.JsonObject):
    default = es_settings_property()
    case_search = es_settings_property()
    hqapps = es_settings_property()
    hqcases = es_settings_property()
    hqdomains = es_settings_property()
    hqgroups = es_settings_property()
    hqusers = es_settings_property()
    ledgers = es_settings_property()
    smslogs = es_settings_property()
    xforms = es_settings_property()


class IntegerProperty(jsonobject.IntegerProperty):
    """
    Overriding jsonobject.IntegerProperty to improve exclude_if_none behavior

    Instead of treating 0 like "none", it only treats literal None as "none".
    """
    def exclude(self, value):
        return self.exclude_if_none and value is None


class SettingsConfig(jsonobject.JsonObject):
    number_of_shards = IntegerProperty(exclude_if_none=True)
    number_of_replicas = IntegerProperty(exclude_if_none=True)


class ElasticsearchNextConfig(jsonobject.JsonObject):
    """The ``elasticsearch_next`` dict in public.yml

    It describes a second Elasticsearch cluster, in inventory group
    ``elasticsearch_next``, that runs beside the current one during a major
    version upgrade (see the "Upgrade to Elasticsearch 9" changelog).
    """
    _allow_dynamic_properties = False

    version = jsonobject.StringProperty(required=True)
    download_sha256 = jsonobject.StringProperty(required=True)
    cluster_name = jsonobject.StringProperty(required=True)
    memory = jsonobject.StringProperty(required=True)
    http_port = jsonobject.IntegerProperty(default=9200)
    tcp_port = jsonobject.IntegerProperty(default=9300)
    service_name = jsonobject.StringProperty(default='elasticsearch_next')
    # "secondary" while HQ reindexes into the cluster and swaps indexes onto it;
    # "default" once HQ uses it for everything
    hq_role = jsonobject.StringProperty(choices=['secondary', 'default'], default='secondary')

    def check(self, groups, public_vars, role_defaults):
        """Raise if the next cluster would collide with the current one"""
        def current(name):
            return public_vars.get(f'elasticsearch_{name}', role_defaults[f'elasticsearch_{name}'])

        if not groups.get('elasticsearch_next'):
            raise ValueError(
                "elasticsearch_next is set in public.yml, "
                "but the inventory has no elasticsearch_next hosts")
        if str(current('version')) == self.version:
            raise ValueError(
                "elasticsearch_next.version must differ from elasticsearch_version: "
                "each version's home, config and data directories are named after it")
        if self.service_name == current('service_name'):
            raise ValueError(
                "elasticsearch_next.service_name must differ from elasticsearch_service_name")
        if set(groups['elasticsearch_next']) & set(groups.get('elasticsearch', [])):
            ports = {current('http_port'), current('tcp_port')}
            if {self.http_port, self.tcp_port} & ports:
                raise ValueError(
                    "elasticsearch_next shares hosts with elasticsearch, so its http_port "
                    "and tcp_port must differ from the current cluster's (use 9201 and 9301)")
        if self.http_port == self.tcp_port:
            raise ValueError("elasticsearch_next.http_port and tcp_port must differ")
