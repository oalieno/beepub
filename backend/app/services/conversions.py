"""Where books are converted: two at a time, whoever asks.

Reading a whole book, or making one of another, takes seconds and for a bad
file minutes, and up to some GB of memory. The threads that serve chapters
are not for that: a few books at once would hold them all.
"""

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

AT_ONCE = 2

_workers = ThreadPoolExecutor(max_workers=AT_ONCE, thread_name_prefix="conversion")


async def run_conversion[**P, T](
    work: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    """Do it when there is room for it. (Whoever awaits this may wait long:
    not with a database connection in hand, where that can be helped. And
    the work must not ask for another conversion, which could never begin.)"""
    return await asyncio.get_running_loop().run_in_executor(
        _workers, lambda: work(*args, **kwargs)
    )
