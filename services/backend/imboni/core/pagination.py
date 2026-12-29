from typing import Annotated, Any

from fastapi import Depends, Query
from pydantic import BaseModel

from imboni.core.db import Connection, fetch_all, fetch_one


class PageParams(BaseModel):
    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def page_params(
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PageParams:
    return PageParams(page=page, page_size=page_size)


Paging = Annotated[PageParams, Depends(page_params)]


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


async def paginate[T: BaseModel](
    conn: Connection,
    model: type[T],
    filtered: str,
    params: dict[str, Any],
    *,
    order: str,
    paging: PageParams,
) -> Page[T]:
    """Run a filtered query one page at a time.

    `filtered` and `order` are SQL written in this codebase. Anything a person typed
    belongs in `params`.
    """
    total = await fetch_one(conn, f"select count(*) as n from ({filtered}) f", params)  # noqa: S608
    rows = await fetch_all(
        conn,
        f"select * from ({filtered}) f order by {order}"  # noqa: S608
        " limit %(limit)s offset %(offset)s",
        {**params, "limit": paging.page_size, "offset": paging.offset},
    )
    return Page[T](
        items=[model.model_validate(row) for row in rows],
        total=total["n"] if total else 0,
        page=paging.page,
        page_size=paging.page_size,
    )
