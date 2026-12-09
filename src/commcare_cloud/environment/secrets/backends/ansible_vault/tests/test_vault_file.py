import os
import tempfile
from unittest.mock import patch

from unmagic import fixture

from commcare_cloud.environment.secrets.backends.ansible_vault.main import (
    AnsibleVaultSecretsBackend,
)

PASSWORD = 'pw'

# `ansible-vault encrypt` of "secrets:\n  COUCH_PASSWORD: s3cret\n" with PASSWORD
ENCRYPTED_VAULT = """\
$ANSIBLE_VAULT;1.1;AES256
35323339663365623361626164643663616432346332646632663136323931366532316261356461
3832383134616665303062373261653832643664336631370a366663643931343866363365353364
34373861613330306138623165336237343465303431333266383135643238363165373466313964
3636343732336631330a373235353566613834326335643134663062666636653464346663373537
65313164663962633965323961333234383631343733346631393162656463306162666236383963
6437326161666664666331613565353936363133363161373563
"""


@fixture
def vault_file():
    with tempfile.TemporaryDirectory() as path, \
            patch.dict(os.environ, {'ANSIBLE_VAULT_PASSWORD': PASSWORD}):
        yield os.path.join(path, 'vault.yml')


@vault_file
def test_load_file_encrypted_by_ansible_vault():
    path = vault_file()
    with open(path, 'w') as f:
        f.write(ENCRYPTED_VAULT)

    backend = AnsibleVaultSecretsBackend('test', path)

    assert backend._get_vault_variables() == {'secrets': {'COUCH_PASSWORD': 's3cret'}}


@vault_file
def test_set_secret_writes_encrypted_file():
    path = vault_file()
    with open(path, 'w') as f:
        f.write(ENCRYPTED_VAULT)

    AnsibleVaultSecretsBackend('test', path)._set_secret('NEW_SECRET', 'value')

    with open(path) as f:
        assert f.read().startswith('$ANSIBLE_VAULT;1.1;AES256\n')
    assert AnsibleVaultSecretsBackend('test', path)._get_vault_variables() == {
        'secrets': {'COUCH_PASSWORD': 's3cret'},
        'NEW_SECRET': 'value',
    }
