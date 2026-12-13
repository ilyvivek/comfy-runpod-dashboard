# ------------------------------------------------------------------
# OVERRIDES the contrib hook (_pyinstaller_hooks_contrib/stdhooks/hook-botocore.py).
#
# WHY: the stock hook runs collect_data_files('botocore'), which copies ~1,900
# files (436 AWS service folders under botocore/data) into every build. This app
# uses boto3 ONLY for the Cloudflare R2 S3 client in backend/model_hosting.py,
# so only the shared top-level data files and the S3 service folder are needed
# (traced with a dummy client + presigned put_object URL + TransferConfig).
# Collecting just those cuts about 1,900 files from every build (the COLLECT
# step is the slow part: exFAT drive + antivirus scanning each new file).
#
# If the app ever uses another AWS service, add 'data/<service>/**/*' below.
# ------------------------------------------------------------------
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.hooks import is_module_satisfies

# Same hidden import as the contrib hook.
if is_module_satisfies('botocore >= 1.4.36'):
    hiddenimports = ['html.parser']

datas = collect_data_files(
    'botocore',
    includes=[
        'data/_retry.json',
        'data/endpoints.json',
        'data/partitions.json',
        'data/sdk-default-configuration.json',
        'data/s3/**/*',
        'cacert.pem',
    ],
)
