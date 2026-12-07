"""Test edition signals and the licensing gate for fallback audio tracks."""
from service.domain import track_retrieval
from service.domain.availability import Window
from service.errors import ServiceError
from tests.test_domain_workflow import Workbench


class TrackTests(Workbench):
    def setUp(self):
        super().setUp()
        raw = self.feed["records"]
        self.tracks = [track_retrieval.normalize(row) for row in raw[:3]]
        self.query = track_retrieval.query({key: self.request[key] for key in (*track_retrieval.REQUIRED, "allow_timing_fallback")})
        self.span = Window(self.request["start_at"], self.request["end_at"])

    def test_direct_fingerprint_is_case_insensitive_and_sorted_first(self):
        eligible = [row for row in self.tracks if not track_retrieval.exclude(row, self.query, self.span, self.at)]
        choices = track_retrieval.rank(eligible, self.query | {"allow_timing_fallback": True}, self.span, self.at)
        self.assertEqual([item["id"] for item in choices], ["fr-direct", "fr-alternate"])
        self.assertEqual([item["evidence"]["route"] for item in choices], ["fingerprint", "timing_review"])

    def test_timing_recall_requires_certified_sync_and_enablement(self):
        alternative = self.tracks[2]
        self.assertFalse(track_retrieval.rank([alternative], self.query, self.span, self.at))
        uncertified = alternative | {"sync_certified": False}
        self.assertFalse(track_retrieval.rank([uncertified], self.query | {"allow_timing_fallback": True}, self.span, self.at))

    def test_territorial_rights_and_partial_license_are_hard_filters(self):
        direct, us_only, alternative = self.tracks
        self.assertEqual(track_retrieval.exclude(us_only, self.query, self.span, self.at), "territorial_rights")
        self.assertEqual(track_retrieval.exclude(direct | {"license_to": self.span.end - 1}, self.query, self.span, self.at),
                         "license_window")
        self.assertIsNone(track_retrieval.exclude(direct | {"license_to": self.span.end}, self.query, self.span, self.at))

    def test_mismatch_direct_fingerprint_is_not_trusted(self):
        direct = self.tracks[0] | {"seconds": self.query["seconds"] + 3}
        self.assertFalse(track_retrieval.rank([direct], self.query, self.span, self.at))

    def test_duplicate_normalized_fingerprints_quarantine_source_row(self):
        raw = self.feed["records"][0]
        code = raw["fingerprints"][0]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            track_retrieval.normalize(raw | {"fingerprints": [code, code.upper()]})

    def test_preferred_language_outranks_exact_fingerprint_of_other_language(self):
        # The screening's first-choice language governs when both editions cover the same territory,
        # languages and window: a same-region English exact copy must not displace the French cut.
        english = self.tracks[0] | {"id": "en-exact", "language": "en", "seconds": self.query["seconds"]}
        french = self.tracks[2] | {"id": "fr-onesec", "seconds": self.query["seconds"] + 1}
        choices = track_retrieval.rank([english, french],
                                       self.query | {"languages": ["fr", "en"], "allow_timing_fallback": True},
                                       self.span, self.at)
        self.assertEqual([item["id"] for item in choices], ["fr-onesec", "en-exact"])
        self.assertEqual(choices[0]["evidence"]["route"], "timing_review")
        self.assertTrue(choices[0]["evidence"]["manual_sync_check"])

    def test_fallback_clearance_needs_target_specific_attestation(self):
        self.live()
        self.call(3, allow_timing_fallback=True)
        with self.assertRaises(ServiceError) as failure:
            self.call(4, option_id="fr-alternate")
        self.assertEqual(failure.exception.status, 422)
        self.assertIn("sync attestation", str(failure.exception))
        with self.assertRaises(ServiceError):
            self.call(4, option_id="fr-alternate", attestation={"reviewer": "auditor1", "fingerprint":
                      "babbccddaabbccdd", "aligned": True})
        checked = self.call(4, option_id="fr-alternate", attestation={"reviewer": "auditor1", "fingerprint":
                            "aabbccddaabbccdd", "aligned": True})
        self.assertEqual(checked["option"]["evidence"]["sync_review"]["reviewer"], "auditor1")
