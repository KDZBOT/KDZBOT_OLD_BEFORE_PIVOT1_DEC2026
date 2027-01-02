import json
import os

# Allow alternate bots (e.g. the e2e test bot) to use a different config file.
_config_path = os.environ.get('KDZMEDIABOT_CONFIG', 'local.json')

# read file
with open(_config_path, 'r') as myfile:
    data=myfile.read()
config = json.loads(data)

def settings(key):
    return config[key]

def getconfig():
	return config
