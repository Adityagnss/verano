/**
 * The Logbook: one place that records everything, as tabs over the same records. Answers is
 * the spreadsheet of model answers, Analysis draws charts for whatever the filters select
 * (the filters are shared between the two), and Model calls lists every call the app made.
 */
"use client"

import { BarChart3, ListTree, Table2 } from "lucide-react"
import { useState } from "react"

import { PageIntro } from "@/components/common/page-intro"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { ALL_PROJECT_PAGES } from "@/lib/nav"

import { useAnswers } from "../hooks"
import { LOGBOOK_COPY } from "../copy"
import { type AnswerFilters, EMPTY_FILTERS } from "../domain"
import { type Paging, useLogOptions } from "../hooks"
import { AnalysisTab } from "./analysis-tab"
import { AnswersTab } from "./answers-tab"
import { CallsTab } from "./calls-tab"

type Tab = "answers" | "analysis" | "calls"
const TABS: { key: Tab; icon: typeof Table2 }[] = [
  { key: "answers", icon: Table2 },
  { key: "analysis", icon: BarChart3 },
  { key: "calls", icon: ListTree },
]

const PAGE = ALL_PROJECT_PAGES.find((p) => p.key === "logbook")!

export function LogbookPage({ projectId }: { projectId: string }) {
  const [tab, setTab] = useState<Tab>("answers")
  const [filters, setFilters] = useState<AnswerFilters>(EMPTY_FILTERS)
  const [paging, setPaging] = useState<Paging>({ sort: "time", order: "desc", offset: 0, limit: 50 })
  const options = useLogOptions(projectId)
  const answers = useAnswers(projectId, EMPTY_FILTERS, { sort: "time", order: "desc", offset: 0, limit: 1 })
  return (
    <div className="mx-auto flex w-full max-w-[96rem] min-w-0 flex-col gap-6">
      <PageIntro
        storageKey="logbook"
        title={PAGE.label}
        what="Every answer every model gave and every model call, in one place you can search, filter and export."
        whenToUse="you want to see exactly what a model said, or why a test case failed"
        youGet="a table of answers with scores, cost and time, and the full detail of any one"
        learnMore="logbook"
        hasContent={(answers.data?.total ?? 0) > 0}
      />
      <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)} className="gap-3">
        <div className="flex flex-col gap-2">
          <TabsList variant="line" aria-label="History views" className="max-w-full overflow-x-auto">
            {TABS.map(({ key, icon: Icon }) => (
              <TabsTrigger key={key} value={key} className="min-h-10 flex-none px-3">
                <Icon aria-hidden />
                {LOGBOOK_COPY.tabs[key]}
              </TabsTrigger>
            ))}
          </TabsList>
          <p className="text-text-secondary text-sm">{LOGBOOK_COPY.tabHints[tab]}</p>
        </div>
        <TabsContent value="answers">
          <AnswersTab
            projectId={projectId}
            options={options.data}
            filters={filters}
            onFilters={setFilters}
            paging={paging}
            onPaging={setPaging}
          />
        </TabsContent>
        <TabsContent value="analysis">
          <AnalysisTab
            projectId={projectId}
            options={options.data}
            filters={filters}
            onFilters={setFilters}
          />
        </TabsContent>
        <TabsContent value="calls">
          <CallsTab projectId={projectId} options={options.data} />
        </TabsContent>
      </Tabs>
    </div>
  )
}
