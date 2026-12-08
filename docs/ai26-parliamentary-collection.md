# AI26 Finnish parliamentary collection (#651)

The parliamentary sampling stream remains part of AI26 (not a new FI27 project).
Store real account rosters and all captures privately. The companion private
inventory records official-link/owner-supplied evidence separately from runtime
reachability. It is intentionally not a complete census. Missing accounts,
candidate pages, and unavailable feeds must be documented instead of guessed.

Generate a private dedicated browser config from the existing AI26 config and
the reviewed private JSON inventory:

```sh
python scripts/build_ai26_parliamentary_config.py \
  --base data/config/ai26.yaml \
  --inventory data/config/parliamentary-source-inventory.json \
  --output data/config/ai26.parliamentary.yaml
```

Use the actual private base config and a fresh output path; the generator does
not overwrite the original. This is a separate roster, not a replacement for
the normal AI26 config. Refresh candidate and MP directories before each election
sampling wave, and verify identity and active public account reachability.

## Bounded media validation (not an automatic deployment)

Set the existing private MongoDB and Allas/S3 settings on the authorized host.
Opt into the isolated parliamentary collection:

```sh
export LACLAUGPT_PROJECT_ID=ai26
export LACLAUGPT_AI26_PARLIAMENTARY_MEDIA=true
export LACLAUGPT_AI26_TIKTOK_PILOT=false
export LACLAUGPT_AI26_COLLECTION_ID=ai26_parliamentary_multimodal
export LACLAUGPT_RECORD_BACKEND=mongodb
export LACLAUGPT_OBJECT_BACKEND=s3
python -m laclaugpt_data_collection.ai26_browser check \
  --study-config data/config/ai26.parliamentary.yaml
python -m laclaugpt_data_collection.ai26_browser backend \
  --study-config data/config/ai26.parliamentary.yaml \
  --data-root data/parliamentary
```

Run the existing Firefox collection tour with the dedicated backend. In another
shell with the same settings, after canonical captures exist:

```sh
python -m laclaugpt_data_collection.ai26_browser media \
  --study-config data/config/ai26.parliamentary.yaml \
  --data-root data/parliamentary --limit 10 --workers 1
```

Confirm distinct X, Instagram and TikTok records, completed object references,
size/checksum metadata, MongoDB refresh, and downstream Analysis consumption
before scaling. This mode uses the existing bounded downloader, not TikTok
inline byte capture; expired/signed URLs or restricted posts may fail. Do not
bypass access controls. Verify the destination Analysis worker consumes the
dedicated collection before reporting processing complete. Keep unpublished
material private. No automatic cron or publication is authorized by this change.

Existing merged RSS sources and the Eduskunta API remain unchanged. Two newly
discovered RSS endpoints are inactive until their runtime XML and duplicate checks
pass. Global AI26 and existing text-only collection remain unchanged by default.
