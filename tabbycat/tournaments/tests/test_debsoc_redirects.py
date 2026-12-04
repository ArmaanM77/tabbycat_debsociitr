from unittest.mock import patch
from types import SimpleNamespace
from urllib.error import HTTPError

from django.db.models import Q
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from tournaments.models import Round, Tournament
from tournaments.debatekeeper_sync import SYNC_URL, SYNC_USER_AGENT, request_dashboard_sync
from tournaments.signals import sync_debatekeeper_after_completion, track_debatekeeper_completion
from tournaments.views import DebateKeeperCompletedRoundsView


class DebateKeeperCompletedRoundTests(SimpleTestCase):
    def test_webhook_identifies_tabs_and_keeps_bearer_auth(self):
        with (
            patch.dict('os.environ', {'DEBATEKEEPER_ROUND_SYNC_SECRET': 'test-secret'}),
            patch('tournaments.debatekeeper_sync.urlopen') as open_url,
        ):
            open_url.return_value.__enter__.return_value.status = 202
            request_dashboard_sync(31)
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, SYNC_URL)
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.get_header('User-agent'), SYNC_USER_AGENT)
        self.assertEqual(request.get_header('Authorization'), 'Bearer test-secret')

    def test_webhook_logs_http_status_without_exposing_credentials(self):
        with (
            patch.dict('os.environ', {'DEBATEKEEPER_ROUND_SYNC_SECRET': 'test-secret'}),
            patch('tournaments.debatekeeper_sync.urlopen',
                  side_effect=HTTPError(SYNC_URL, 403, 'Blocked', {}, None)),
            self.assertLogs('tournaments.debatekeeper_sync', level='WARNING') as logs,
        ):
            request_dashboard_sync(31)
        self.assertIn('round 31 (HTTP 403)', logs.output[0])
        self.assertNotIn('test-secret', logs.output[0])

    def test_new_completion_queues_after_commit_and_resaves_do_not_queue(self):
        round_ = SimpleNamespace(pk=9, completed=True, tournament=SimpleNamespace(slug='apd-december-26'))
        with (
            patch('tournaments.signals.Round.objects') as rounds,
            patch('tournaments.signals.transaction.on_commit') as on_commit,
            patch('tournaments.signals.request_dashboard_sync') as sync,
        ):
            already_saved = rounds.using.return_value.filter.return_value.exists
            already_saved.return_value = False
            track_debatekeeper_completion(Round, round_, using='default')
            sync_debatekeeper_after_completion(Round, round_, using='default')
            sync.assert_not_called()
            callback = on_commit.call_args.args[0]
            callback()
            sync.assert_called_once_with(9)
            already_saved.return_value = True
            track_debatekeeper_completion(Round, round_, using='default')
            sync_debatekeeper_after_completion(Round, round_, using='default')
            on_commit.assert_called_once()

    def test_feed_only_includes_completion_markers_for_nonsilent_debsoc_rounds(self):
        with patch('tournaments.views.Round.objects') as rounds:
            rows = rounds.filter.return_value.order_by.return_value.values_list
            rows.return_value = [(3, 'apd-december-26', 3), (17, 'bpd-december-26', 1)]
            request = RequestFactory().get(reverse('debatekeeper-completed-rounds'))
            response = DebateKeeperCompletedRoundsView.as_view()(request)

        rounds.filter.assert_called_once_with(
            Q(tournament__slug__startswith='apd-') | Q(tournament__slug__startswith='bpd-'),
            completed=True, silent=False,
        )
        rows.assert_called_once_with('pk', 'tournament__slug', 'seq')
        self.assertJSONEqual(response.content, {
            'completed_round_ids': [3, 17],
            'completed_rounds': [
                {'tournament_slug': 'apd-december-26', 'seq': 3},
                {'tournament_slug': 'bpd-december-26', 'seq': 1},
            ],
        })
        self.assertEqual(response['Access-Control-Allow-Origin'], '*')


class LatestDebSocTournamentRedirectTests(TestCase):
    def create_tournament(self, slug, *, active=True):
        return Tournament.objects.create(
            name=slug,
            short_name=slug,
            slug=slug,
            active=active,
        )

    def test_apd_redirects_to_newest_active_month(self):
        self.create_tournament('apd-july-26')
        newest = self.create_tournament('apd-august-26')
        self.create_tournament('apd-september-26', active=False)

        response = self.client.get(reverse('latest-apd-tournament'))

        self.assertRedirects(response, newest.get_public_url(), fetch_redirect_response=False)

    def test_bpd_redirects_to_newest_active_month(self):
        newest = self.create_tournament('bpd-august-26')

        response = self.client.get(reverse('latest-bpd-tournament'))

        self.assertRedirects(response, newest.get_public_url(), fetch_redirect_response=False)

    def test_missing_format_returns_to_site_index(self):
        response = self.client.get(reverse('latest-apd-tournament'))

        self.assertRedirects(response, reverse('tabbycat-index'), fetch_redirect_response=False)
