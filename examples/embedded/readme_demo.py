"""The README demo: Alice consents, two hops narrow, the third hop is refused before it leaves."""

import asyncio

from agentic_auth.embedded import EmbeddedControlPlane, PolicyDenied

MANIFESTS = "examples/drift-fixture/manifests"
CLOSE_ACCOUNT = "mcp://accounts.internal/terminate_account"


async def main() -> None:
    async with EmbeddedControlPlane.open(MANIFESTS, override_reason="demo") as cp:
        client = cp.client()
        ctx = (await client.consent(scope="bank-assistant", user_sub="user:alice")).context()
        _, ctx = await client.hop(ctx, target="agent://balance-agent", data_class="account.read")
        _, ctx = await client.hop(ctx, target="agent://support-agent", data_class="kb.internal")
        print("allow ", " → ".join(ctx.act_chain))
        try:
            await client.authorize(ctx, target=CLOSE_ACCOUNT, data_class="account.write")
        except PolicyDenied as err:
            print("deny  ", ctx.caller, "→", CLOSE_ACCOUNT, err.reason.value, "at hop", err.hop)


asyncio.run(main())
