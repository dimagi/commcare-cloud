import json
import logging
import os
import pickle
import time
from io import open

from ansible_collections.amazon.aws.plugins.lookup import secretsmanager_secret
from cryptography.fernet import Fernet, InvalidToken

from commcare_cloud.secret_masking import register_secret_value

__metaclass__ = type


DOCUMENTATION = secretsmanager_secret.DOCUMENTATION
RETURN = secretsmanager_secret.RETURN

LOOKUP_IN_PROGRESS_ON_ANOTHER_FORK = b'FETCHING'


class LookupModule(secretsmanager_secret.LookupModule):
    """
    commcare-cloud's wrapper around amazon.aws.secretsmanager_secret

    Adds commcare-cloud specific caching to the lookup plugin for big speedup
    Also assumes the value is json and returns the string json-decoded unlike secretsmanager_secret.

    To cache even between forks of the same process/run, we use a one-time process-wide key
    to encrypt values and write them to disk in files <env_dir>/.generated/.
    After the run is over, the encryption key is lost to time and the files are useless
    and indecipherable even by the person who ran it.
    """
    def run(self, terms, variables, **kwargs):
        term, = terms
        value = self.get_cache(term, inventory_dir=variables['inventory_dir'])
        try:
            if value is Ellipsis:
                logging.debug('Fetching secret {}'.format(terms))
                try:
                    # default value for region is None.
                    if 'region' not in kwargs:
                        kwargs['region'] = os.environ['AWS_REGION']
                    value = super(LookupModule, self).run(terms, variables, **kwargs)
                except Exception as e:
                    logging.debug('Caching error fetching secret: {}'.format(e))
                    value = e
                self.set_cache(term, value, inventory_dir=variables['inventory_dir'])
        except Exception as e:
            logging.warning('There was an error fetching or caching the secret: {}'.format(e))
            raise

        if isinstance(value, Exception):
            raise value
        else:
            # This line makes this plugin not a drop-in replacement for secretsmanager_secret.
            # Doing the json decoding here (and thus assuming that the secrets are all json encoded)
            # is less elegant than doing it outside this plugin, but greatly simplified the error handling.
            values = [json.loads(item) for item in value]
            secret_name = term.rsplit('/', 1)[-1]
            for item in values:
                register_secret_value((secret_name,), item)
            return values

    def get_cache(self, term, inventory_dir):
        start_time = time.time()

        def elapsed_seconds():
            return time.time() - start_time

        while elapsed_seconds() < 5.0:
            # - If this fork is the first one to do the lookup, it'll meet an empty cache
            # and claim it by writing the special value LOOKUP_IN_PROGRESS_ON_ANOTHER_FORK to it,
            # and then write the result to the cache when it's done.
            # - If this fork is not the first one to do the lookup, it'll either
            #   - see LOOKUP_IN_PROGRESS_ON_ANOTHER_FORK in the cache and wait to try again and then eventually
            #   - see a value in the cache and use that value
            #   - or if it waits longer than 5 seconds, will fail hard
            try:
                with open(self._secrets_cache_filename(term, inventory_dir=inventory_dir), 'rb') as f:
                    contents = f.read()
                    if contents == LOOKUP_IN_PROGRESS_ON_ANOTHER_FORK:
                        # If another fork is in the progress of looking this up
                        # wait a short while and then try again from the top of the while True loop
                        time.sleep(.100)
                        continue
                    return pickle.loads(Fernet(self._encryption_key()).decrypt(contents))
            except (IOError, InvalidToken, pickle.UnpicklingError):
                with open(self._secrets_cache_filename(term, inventory_dir=inventory_dir), 'wb') as f:
                    f.write(LOOKUP_IN_PROGRESS_ON_ANOTHER_FORK)
                return Ellipsis

        logging.error("Timed out waiting for thread to look up secret")
        # Because of the error-swallowing that happens in the ansible calling context,
        # the error message that we get from exiting makes much more sense and is easier to trace back.
        exit(-1)

    def set_cache(self, term, value, inventory_dir):
        try:
            with open(self._secrets_cache_filename(term, inventory_dir=inventory_dir), 'wb') as f:
                f.write(Fernet(self._encryption_key()).encrypt(pickle.dumps(value)))
        except Exception as e:
            logging.warning('There was an error caching the secret {}'.format(e))
            raise

    def _encryption_key(self):
        return os.environ['AWS_SECRETS_CACHE_KEY']

    def _secrets_cache_filename(self, term, inventory_dir):
        dir_name = os.path.join(inventory_dir, '.generated')
        if not os.path.isdir(dir_name):
            os.mkdir(dir_name)

        return os.path.join(dir_name, 'secrets_cache_{}'.format(hash(term)))
