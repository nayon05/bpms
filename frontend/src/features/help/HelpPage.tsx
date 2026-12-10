import { useQuery } from "@tanstack/react-query";
import { useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { ManualBlock, ManualContent, ManualSection, ManualSpan } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { SearchField } from "../../components/forms/SearchField";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { fallbackMessage, linkablePath, searchSections } from "../../lib/helpManual";
import { roleLabel } from "../../lib/navigation";
import { homePath, type CurrentUser } from "../../lib/permissions";

/** Ids get a prefix so manual headings can never collide with ids the application uses (for example "main"). */
const anchor = (id: string) => `help-${id}`;

function Spans({ spans, user }: { spans: readonly ManualSpan[]; user: CurrentUser | null }) {
  return (
    <>
      {spans.map((s, i) => {
        if (s.kind === "strong") return <strong key={i} className="font-semibold text-slate-900">{s.text}</strong>;
        if (s.kind === "code") return <code key={i} className="rounded bg-slate-100 px-1 py-0.5 text-[0.85em] text-slate-800">{s.text}</code>;
        if (s.kind === "link") {
          const to = linkablePath(user, s.href);
          return to ? <Link key={i} to={to} className="font-medium text-sky-700 underline underline-offset-2 hover:text-sky-900">{s.text}</Link> : <span key={i}>{s.text}</span>;
        }
        return <span key={i}>{s.text}</span>;
      })}
    </>
  );
}

function Block({ block, user }: { block: ManualBlock; user: CurrentUser | null }): ReactNode {
  switch (block.kind) {
    case "paragraph":
      return <p className="leading-relaxed"><Spans spans={block.spans} user={user} /></p>;
    case "note":
      return (
        <div className="rounded-md border-l-4 border-sky-400 bg-sky-50 px-4 py-3 text-sky-950">
          <span className="sr-only">Note: </span><Spans spans={block.spans} user={user} />
        </div>
      );
    case "list": {
      const items = block.items.map((item, i) => <li key={i} className="pl-1 leading-relaxed"><Spans spans={item} user={user} /></li>);
      return block.ordered
        ? <ol className="list-decimal space-y-1.5 pl-6 marker:font-semibold marker:text-slate-500">{items}</ol>
        : <ul className="list-disc space-y-1.5 pl-6 marker:text-slate-400">{items}</ul>;
    }
    case "table":
      return (
        <div className="overflow-x-auto rounded-md border border-slate-200">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50">
              <tr>{block.header.map((h, i) => <th key={i} scope="col" className="px-3 py-2 text-left font-semibold text-slate-700"><Spans spans={h} user={user} /></th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {block.rows.map((row, r) => (
                <tr key={r}>{row.map((cell, c) => <td key={c} className="px-3 py-2 align-top"><Spans spans={cell} user={user} /></td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      );
  }
}

function Contents({ sections }: { sections: readonly ManualSection[] }) {
  return (
    <ul className="space-y-0.5 text-sm">
      {sections.map((s) => (
        <li key={s.id}>
          <a href={`#${anchor(s.id)}`}
            className={`block rounded px-2 py-1 hover:bg-slate-100 hover:text-slate-900 ${s.level > 2 ? "pl-5 text-slate-600" : "font-medium text-slate-800"}`}>
            {s.title}
          </a>
        </li>
      ))}
    </ul>
  );
}

function SectionView({ section, user }: { section: ManualSection; user: CurrentUser | null }) {
  const headingId = `${anchor(section.id)}-title`;
  const page = section.route && section.route !== "/help" ? linkablePath(user, section.route) : null;
  const Heading = section.level > 2 ? "h3" : "h2";
  return (
    <section id={anchor(section.id)} aria-labelledby={headingId}
      className={`scroll-mt-20 space-y-3 ${section.level > 2 ? "pt-2" : "border-t border-slate-200 pt-6 first:border-t-0 first:pt-0"}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <Heading id={headingId} className={section.level > 2 ? "text-base font-semibold text-slate-900" : "text-lg font-semibold text-slate-900"}>
          {section.title}
        </Heading>
        {page && (
          <Link to={page} className="text-sm font-medium text-sky-700 hover:text-sky-900">
            Open page<span className="sr-only">: {section.title}</span> <span aria-hidden="true">&rarr;</span>
          </Link>
        )}
      </div>
      {section.blocks.map((b, i) => <Block key={i} block={b} user={user} />)}
    </section>
  );
}

function ManualView({ manual, user }: { manual: ManualContent; user: CurrentUser | null }) {
  const [query, setQuery] = useState("");
  const shown = useMemo(() => searchSections(manual.sections, query), [manual.sections, query]);
  const searching = query.trim() !== "";
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-sky-700">User manual · {roleLabel(manual.role)}</p>
            <h1 className="mt-1 text-2xl font-semibold text-slate-900">{manual.title}</h1>
          </div>
          <Link to={homePath(user)} className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50">
            &larr; Back to dashboard
          </Link>
        </div>
        <div className="mt-3 space-y-3 text-sm text-slate-700">{manual.description.map((b, i) => <Block key={i} block={b} user={user} />)}</div>
        <div className="mt-4">
          <SearchField id="help-search" label="Search this manual" value={query} onChange={setQuery} placeholder="e.g. late entry" />
          {searching && (
            <p role="status" className="mt-1 text-xs text-slate-600">
              {shown.length === 0 ? `No section matches “${query.trim()}”.` : `${shown.length} of ${manual.sections.length} sections match.`}
            </p>
          )}
        </div>
      </header>

      <div className="lg:grid lg:grid-cols-[15rem_minmax(0,1fr)] lg:gap-8">
        <details className="mb-4 rounded-lg border border-slate-200 bg-white p-3 lg:hidden">
          <summary className="cursor-pointer text-sm font-semibold text-slate-800">Contents</summary>
          <div className="mt-2"><Contents sections={shown} /></div>
        </details>
        <nav aria-label="Contents" className="hidden lg:block">
          <div className="sticky top-20 max-h-[calc(100vh-6rem)] overflow-y-auto">
            <p className="mb-2 px-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Contents</p>
            <Contents sections={shown} />
          </div>
        </nav>
        <article className="min-w-0 space-y-6 rounded-lg border border-slate-200 bg-white p-5 text-sm text-slate-700 shadow-sm sm:p-8">
          {shown.length === 0
            ? <p className="py-6 text-center text-slate-600">Nothing matches your search. Try other words, or clear the search.</p>
            : shown.map((s) => <SectionView key={s.id} section={s} user={user} />)}
        </article>
      </div>
    </div>
  );
}

/** The signed-in user's OWN manual. There is no way to ask for another one: the request carries no role, file or manual name. */
export function HelpPage() {
  const api = useApi();
  const user = useCurrentUser();
  const manual = useQuery({
    queryKey: ["help", "manual", user?.id ?? null],   // per account: never show a previous user's manual from the cache
    queryFn: () => api.help.manual(),
    staleTime: 5 * 60_000,
  });
  return (
    <QueryState query={manual}>
      {(data) => data.manual ? <ManualView manual={data.manual} user={user} /> : (
        <div className="mx-auto max-w-2xl space-y-4">
          <h1 className="text-xl font-semibold">Help</h1>
          <Alert kind="info" title="No user manual available">{fallbackMessage(data.reason)}</Alert>
          <Link to={homePath(user)} className="inline-block text-sm font-medium text-sky-700 hover:text-sky-900">&larr; Back to dashboard</Link>
        </div>
      )}
    </QueryState>
  );
}
