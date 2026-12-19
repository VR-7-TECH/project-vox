from unittest.mock import patch

import httpx

from vox.dispatch import connector, dispatch, message, payload

from .test_business import Fixture


class Delivery(Fixture):
    def test_mail_to_memory_only(self):
        self.place()
        inbox = []

        def accept(event):
            inbox.append(message(event, "vox@example.invalid", "buyer@example.invalid"))

        self.assertEqual(dispatch(self.store, "mail", accept), 1)
        self.assertEqual(dispatch(self.store, "mail", accept), 0)
        self.assertIn("$796.00", inbox[0].get_content())
        self.assertNotIn("4826", inbox[0].get_content())

    def test_uncertain_mail_stops(self):
        self.place()

        def uncertain(event):
            raise TimeoutError

        with self.assertRaises(RuntimeError):
            dispatch(self.store, "mail", uncertain)
        with self.assertRaises(RuntimeError):
            dispatch(self.store, "mail", lambda e: self.fail())

    def test_erp_contract_retry_and_cancellation(self):
        self.place()
        self.send(self.send("cancel")["code"], "approve")
        with patch.dict(
            "os.environ",
            VOX_ERP_URL="https://erp.example.invalid/events",
            VOX_ERP_TOKEN="unit-test",
        ):
            post = connector("erp")
        with patch("vox.dispatch.httpx.post", side_effect=httpx.ConnectError("offline")) as fail:
            with self.assertRaises(RuntimeError):
                dispatch(self.store, "erp", post)
            first = fail.call_args.kwargs["headers"]["Idempotency-Key"]
        with patch("vox.dispatch.httpx.post") as receiver:
            self.assertEqual(dispatch(self.store, "erp", post), 2)
            self.assertEqual(receiver.call_args_list[0].kwargs["headers"]["Idempotency-Key"], first)
            self.assertEqual(receiver.call_args_list[0].kwargs["json"]["total_cents"], 79600)
            self.assertEqual(receiver.call_args_list[1].kwargs["json"]["status"], "cancelled")

    def test_crm_minimized(self):
        self.place()
        x = payload(dict(self.sql("select * from outbox")[0]), "crm")
        self.assertNotIn("items", x)
        self.assertNotIn("address", x)

    def test_insecure_destination_rejected(self):
        with patch.dict(
            "os.environ", VOX_ERP_URL="http://untrusted.invalid", VOX_ERP_TOKEN="unit-test"
        ):
            with self.assertRaises(ValueError):
                connector("erp")
