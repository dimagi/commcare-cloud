# java

This roles installs OpenJDK Java, any version can be installed
but 7 is used by default (which may not be available on all O/S releases).

*NOTE:* Only x86_64 is supported.

Vendored from [sansible/java](https://github.com/sansible/java)
v2.1.4. Upstream is not maintained for current ansible-core, so changes are
made here.


## Tags

This role uses one tag: **build**

* `build` - Installs OpenJDK Java.


## Arguments

Argument | Default | Description
----------|---------|------------
sansible_java_apt_repo | See defaults | deb822_repository options for the repo to grab packages from
sansible_java_set_as_default | yes | Set the installed version as default
sansible_java_version | 7 | The Java version to be installed


## Example Playbook

To install OpenJDK Java 8, as `deploy_logstash.yml` does:

```YAML
- name: Install Java
  hosts: sandbox

  roles:
    - role: sansible.java
      sansible_java_version: 8
```
