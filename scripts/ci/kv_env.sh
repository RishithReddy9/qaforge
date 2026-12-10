#!/usr/bin/env bash
# Load the eval model settings from Azure Key Vault into the job environment (after azure/login).
# Every secret named eval-<name> becomes the variable <NAME>:  eval-genailab-api-key -> GENAILAB_API_KEY.
# Values are masked in the log and never written to disk.
set -euo pipefail
: "${KEY_VAULT_NAME:?set the KEY_VAULT_NAME repository variable}"
names=$(az keyvault secret list --vault-name "$KEY_VAULT_NAME" --query "[?starts_with(name,'eval-')].name" -o tsv)
[ -n "$names" ] || { echo "No secrets named eval-* in $KEY_VAULT_NAME"; exit 1; }
for n in $names; do
  var=$(echo "${n#eval-}" | tr 'a-z-' 'A-Z_')
  val=$(az keyvault secret show --vault-name "$KEY_VAULT_NAME" --name "$n" --query value -o tsv)
  echo "::add-mask::$val"
  { echo "$var<<QF_EOF"; echo "$val"; echo "QF_EOF"; } >> "$GITHUB_ENV"
  echo "loaded $var"
done
