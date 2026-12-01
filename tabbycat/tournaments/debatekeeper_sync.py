"""Request a DebateKeeper refresh after a newly completed round commits."""
import logging
import os
from urllib.error import URLError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)
SYNC_URL = 'https://debatekeeper-manual-sync.armaanmahajanbg.workers.dev/round-completed'


def request_dashboard_sync(round_id):
    secret = os.environ.get('DEBATEKEEPER_ROUND_SYNC_SECRET')
    if not secret:
        return
    request = Request(SYNC_URL, method='POST', headers={'Authorization': f'Bearer {secret}'}, data=b'')
    try:
        with urlopen(request, timeout=4) as response:
            if response.status != 202:
                logger.warning('DebateKeeper did not accept the sync for round %s', round_id)
    except (URLError, TimeoutError, OSError):
        # Never undo a round because an external service is offline. The
        # regular scheduled mirror sync remains the fallback.
        logger.warning('Could not queue DebateKeeper sync for round %s', round_id)
