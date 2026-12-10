/**
 * The "..." menu on a project card: change its settings (name and the smallest improvement worth proving), or
 * delete it with everything in it. Deleting asks first and says what is lost; a name that another project already
 * uses is refused with the server's message.
 */
"use client"

import { MoreHorizontal, Pencil, Trash2 } from "lucide-react"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { ErrorMessage } from "@/components/common/error-message"
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"

import { useDeleteProject, useUpdateProject } from "../hooks"

const MIN_EFFECT_FLOOR = 0.01
const MIN_EFFECT_CEILING = 0.99

export function ProjectActions({ id, name, minEffect }: { id: string; name: string; minEffect: number }) {
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [draft, setDraft] = useState(name)
  const [effectDraft, setEffectDraft] = useState(String(minEffect))
  const update = useUpdateProject(id)
  const remove = useDeleteProject(id)
  const effect = Number(effectDraft)
  const effectValid = effectDraft.trim() !== "" && effect >= MIN_EFFECT_FLOOR && effect <= MIN_EFFECT_CEILING

  function submit(event: FormEvent) {
    event.preventDefault()
    update.mutate(
      { name: draft.trim(), min_effect: effect },
      {
        onSuccess: () => {
          setEditing(false)
          toast.success("Project settings saved.")
        },
      },
    )
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger
          render={
            <Button variant="ghost" size="icon" className="size-10" aria-label={`Actions for ${name}`}>
              <MoreHorizontal aria-hidden />
            </Button>
          }
        />
        <DropdownMenuContent align="end">
          <DropdownMenuItem
            className="min-h-10"
            onClick={() => {
              setDraft(name)
              setEffectDraft(String(minEffect))
              update.reset()
              setEditing(true)
            }}
          >
            <Pencil aria-hidden />
            Settings
          </DropdownMenuItem>
          <DropdownMenuItem
            className="text-destructive min-h-10"
            onClick={() => {
              remove.reset()
              setDeleting(true)
            }}
          >
            <Trash2 aria-hidden />
            Delete project
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={editing} onOpenChange={setEditing}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Project settings</DialogTitle>
            <DialogDescription>Each project needs its own name.</DialogDescription>
          </DialogHeader>
          <form onSubmit={submit} className="flex flex-col gap-3">
            <Label htmlFor={`name-${id}`}>Name</Label>
            <Input
              id={`name-${id}`}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              maxLength={200}
              className="h-10"
              autoFocus
            />
            <Label htmlFor={`min-effect-${id}`}>Smallest improvement worth proving</Label>
            <Input
              id={`min-effect-${id}`}
              type="number"
              inputMode="decimal"
              step={0.01}
              min={MIN_EFFECT_FLOOR}
              max={MIN_EFFECT_CEILING}
              value={effectDraft}
              onChange={(e) => setEffectDraft(e.target.value)}
              aria-invalid={!effectValid}
              className="h-10"
            />
            <p className="text-text-muted text-xs">
              On a 0 to 1 quality scale. Verano plans how many test cases a verdict needs from this number; a
              larger value needs fewer cases.
            </p>
            <ErrorMessage error={update.error} />
            <Button
              type="submit"
              size="lg"
              className="min-h-10"
              disabled={!draft.trim() || !effectValid || update.isPending}
            >
              {update.isPending ? "Saving..." : "Save settings"}
            </Button>
          </form>
        </DialogContent>
      </Dialog>

      <AlertDialog open={deleting} onOpenChange={setDeleting}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {name}?</AlertDialogTitle>
            <AlertDialogDescription>
              This removes the project and everything in it: prompts, test cases, runs, results and saved
              keys. It cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <ErrorMessage error={remove.error} />
          <AlertDialogFooter>
            <AlertDialogCancel className="min-h-10">Keep project</AlertDialogCancel>
            <Button
              variant="destructive"
              className="min-h-10"
              disabled={remove.isPending}
              onClick={() =>
                remove.mutate(undefined, {
                  onSuccess: () => {
                    setDeleting(false)
                    toast.success("Project deleted.")
                  },
                })
              }
            >
              {remove.isPending ? "Deleting..." : "Delete project"}
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
