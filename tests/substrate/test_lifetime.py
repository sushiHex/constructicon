"""Owned joins preserve observations, not just an interrupted boolean."""

import asyncio

import pytest

from constructicon.substrate._lifetime import deadline, finish_owned


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.parametrize("when", ["during", "before"])
async def test_join_retains_original_cancellation_and_cleanup_failure(fails, when):
    release = asyncio.Event()
    error = RuntimeError("owned failure")

    async def work():
        await release.wait()
        if fails:
            raise error
        return 42

    owned = asyncio.create_task(work())

    async def join():
        if when == "before":
            asyncio.current_task().cancel("first cancellation")
        return await finish_owned(owned)

    owner = asyncio.create_task(join())
    await asyncio.sleep(0)
    if when == "during":
        owner.cancel("first cancellation")
    await asyncio.sleep(0)
    owner.cancel("later cancellation")
    await asyncio.sleep(0)
    assert not owner.done() and not owned.done()
    release.set()
    caught = None
    try:
        await owner
    except BaseException as exc:
        caught = exc
    if fails:
        assert isinstance(caught, BaseExceptionGroup)
        assert error in caught.exceptions
        cancellation = caught.exceptions[0]
    else:
        cancellation = caught
    assert isinstance(cancellation, asyncio.CancelledError)
    assert cancellation.args == ("first cancellation",)
    assert owned.done()


async def test_owned_task_cancellation_is_not_a_second_owner_cancellation():
    async def work():
        raise asyncio.CancelledError("owned operation")

    caught = None
    try:
        await finish_owned(asyncio.create_task(work()))
    except BaseException as exc:
        caught = exc
    assert isinstance(caught, asyncio.CancelledError)
    assert caught.args == ("owned operation",)


@pytest.mark.parametrize("delay", [False, True])
async def test_pending_owner_and_owned_cancellation_are_distinct(delay):
    async def work():
        if delay:
            await asyncio.sleep(.001)
        raise asyncio.CancelledError("owned operation")

    async def join():
        asyncio.current_task().cancel("owner")
        await finish_owned(asyncio.create_task(work()))

    caught = None
    try:
        await asyncio.create_task(join())
    except BaseException as exc:
        caught = exc
    assert isinstance(caught, BaseExceptionGroup)
    assert [error.args for error in caught.exceptions] == [("owner",), ("owned operation",)]


async def test_completed_failure_does_not_skip_pending_caller_cancellation():
    error = ValueError("completed failure")

    async def work():
        raise error

    owned = asyncio.create_task(work())
    await asyncio.wait((owned,))

    async def join():
        asyncio.current_task().cancel("owner")
        await finish_owned(owned)

    caught = None
    try:
        await asyncio.create_task(join())
    except BaseException as exc:
        caught = exc
    assert isinstance(caught, BaseExceptionGroup)
    assert caught.exceptions[0].args == ("owner",) and caught.exceptions[1] is error


async def test_deadline_expiry_over_a_pending_await_says_its_message():
    with pytest.raises(TimeoutError) as raised:
        async with deadline(0.05, "named deadline expired"):
            await asyncio.Event().wait()
    assert str(raised.value) == "named deadline expired"
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


async def test_deadline_passes_the_body_timeout_through_as_the_same_object():
    inner = TimeoutError("inner")
    with pytest.raises(TimeoutError) as raised:
        async with deadline(30, "named deadline expired"):
            raise inner
    assert raised.value is inner


async def _raise_inner_on_cancel():
    try:
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        raise TimeoutError("inner") from None


async def _expire_nested_on_cancel():
    try:
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        async with asyncio.timeout(0):
            await asyncio.Event().wait()


@pytest.mark.parametrize("unwind", [_raise_inner_on_cancel, _expire_nested_on_cancel],
                         ids=["raise", "nested-timeout"])
async def test_deadline_never_relabels_a_body_timeout_raised_while_it_unwinds(unwind):
    # The scope has expired, so only the foreign mark keeps the body's own.
    caught = []
    with pytest.raises(TimeoutError) as raised:
        async with deadline(0.05, "named deadline expired"):
            try:
                await unwind()
            except TimeoutError as exc:
                caught.append(exc)
                raise
    assert raised.value is caught[0]
    assert str(raised.value) != "named deadline expired"


async def test_external_cancellation_through_a_deadline_stays_cancellation():
    entered, observed = asyncio.Event(), []

    async def owner():
        try:
            async with deadline(30, "named deadline expired"):
                entered.set()
                await asyncio.Event().wait()
        except asyncio.CancelledError:
            observed.append(asyncio.current_task().cancelling())
            raise

    task = asyncio.create_task(owner())
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert observed == [1]


async def test_deadline_lets_a_finished_body_complete():
    async with deadline(30, "named deadline expired"):
        value = await asyncio.sleep(0, "done")
    assert value == "done"
