"""Ensures the raw-credential email endpoints stay removed."""


async def test_raw_smtp_imap_endpoints_are_gone(client):
    for path in (
        "/communications/emails/send-real",
        "/communications/emails/sync-real",
    ):
        resp = await client.post(path, json={})
        assert resp.status_code == 404, f"{path} should not exist"
