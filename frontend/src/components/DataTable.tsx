import { useMemo, useState, type ReactNode } from "react";

export interface Column<T> {
  key: string;
  header: string;
  render: (row: T) => ReactNode;
  sortValue?: (row: T) => number | string;
  align?: "left" | "right" | "center";
}

export function DataTable<T>(props: {
  rows: T[];
  columns: Column<T>[];
  pageSize?: number;
  initialSort?: { key: string; desc: boolean };
  rowKey: (row: T, index: number) => string | number;
}) {
  const pageSize = props.pageSize ?? 15;
  const [sort, setSort] = useState(props.initialSort ?? null);
  const [page, setPage] = useState(0);

  const sorted = useMemo(() => {
    const column = props.columns.find((c) => c.key === sort?.key);
    if (!sort || !column?.sortValue) return props.rows;
    const value = column.sortValue;
    return [...props.rows].sort((a, b) => {
      const left = value(a);
      const right = value(b);
      const order = left < right ? -1 : left > right ? 1 : 0;
      return sort.desc ? -order : order;
    });
  }, [props.rows, props.columns, sort]);

  const pages = Math.max(1, Math.ceil(sorted.length / pageSize));
  const current = Math.min(page, pages - 1);
  const visible = sorted.slice(current * pageSize, current * pageSize + pageSize);

  const toggleSort = (key: string) => {
    setPage(0);
    setSort((previous) => (previous?.key === key ? { key, desc: !previous.desc } : { key, desc: true }));
  };

  return (
    <div className="table-wrap">
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              {props.columns.map((column) => (
                <th key={column.key} style={{ textAlign: column.align ?? "left" }}>
                  {column.sortValue ? (
                    <button type="button" className="th-sort" onClick={() => toggleSort(column.key)}>
                      {column.header}
                      <span className="sort-mark" aria-hidden>
                        {sort?.key === column.key ? (sort.desc ? "↓" : "↑") : "↕"}
                      </span>
                    </button>
                  ) : (
                    column.header
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.map((row, index) => (
              <tr key={props.rowKey(row, current * pageSize + index)}>
                {props.columns.map((column) => (
                  <td key={column.key} style={{ textAlign: column.align ?? "left" }}>
                    {column.render(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="pager">
          <span>
            {current * pageSize + 1}–{Math.min(sorted.length, (current + 1) * pageSize)} of {sorted.length}
          </span>
          <div>
            <button type="button" className="btn btn-ghost" disabled={current === 0} onClick={() => setPage(current - 1)}>
              ← Prev
            </button>
            <button
              type="button"
              className="btn btn-ghost"
              disabled={current >= pages - 1}
              onClick={() => setPage(current + 1)}
            >
              Next →
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
