---
name: agent-ops
description: "Use when creating, changing or auditing an agent, skill, hook or scheduled job; when splitting work between agents; and when the user asks to turn a workflow into a skill or automation (\"save this as a skill\", \"lưu thành skill\", \"tạo agent\", \"tự động hóa việc này\"). Not for ordinary code changes: those use lexilingo-change."
---

# Running agents and skills

`CLAUDE.md`, `AGENTS.md` and `lexilingo-change` take precedence over this file.

## 1. Restate the goal only when it matters

Skip the restatement by default and start working. Restate the outcome, the scope and the evidence of
done, in a few lines, only when a misunderstanding would be costly: the request has two readings that
lead to different work, the work is large or hard to undo, or it touches production. Ask when the
readings differ or the step needs approval; otherwise continue without waiting.

## 2. Pick the smallest form that works

Take the first row that fits:

| The work is | Build |
|---|---|
| The same steps every time, no judgment | A script, Python by default, with a test; a skill may call it |
| A rule that must always hold | A guard test or a hook, plus a line in `CLAUDE.md` |
| A repeatable procedure that needs judgment | A skill |
| Work that needs its own context, tools or model | An agent |
| Done once | Nothing: just do it |

A script that writes data or spends quota is dry-run by default.

## 3. Few agents, one manager

- The main session is the manager: it holds the goal, delegates, checks results and answers the user.
  Specialists do not manage other specialists.
- Before adding an agent, read the descriptions in `.claude/agents/` of the main
  checkout (not tracked by Git, so a worktree does not have it). Extend one that covers most of
  the job. Add a new one only if it needs different tools, a different model or a separate context,
  and say which.
- Two agents whose descriptions match the same request are a defect: merge them or narrow one.
- Spawn agents only when the user or a project rule (`AGENTS.md`) asks for them. Otherwise do the work in the current session.

## 4. One context per workstream

- Unrelated workstreams get separate sessions or agents, and each code change its own worktree.
- An agent starts without this conversation. Its brief states the goal, the relevant paths, the
  constraints, what is already known or ruled out, and what to return.
- Ask for conclusions with `file:line` evidence, not file dumps.
- Give each agent only the tools it needs; a reviewer gets no write tools.

## 5. Turn taught work into a skill

1. **Observe.** Do the task once with the user's guidance. Note the steps and the decisions.
2. **Correct.** Record each correction together with its reason.
3. **Save.** Write the skill only when the user asks for one, once the result is accepted.
4. **Automate.** When the user wants it, and only after the skill has worked on a real task without correction: move its fixed
   steps into a script, then add a trigger if one is needed (section 6).

A good skill:
- has a description that says when to use it, in the words the user would type, and when not to;
- holds what a capable model would not already know: project facts, decisions, traps;
- gives the reason for a rule that is not obvious, and links to docs instead of copying them;
- updates an existing skill when one already covers the topic.

Skills live in Git, not in chat history: `.claude/skills/<name>/SKILL.md`, shipped by PR. `.gitignore`
ignores that folder by default, so add `!.claude/skills/<name>/` and confirm with `git status`.
Never put secrets or learner data in a skill.

## 6. Run on events, not on the clock

- Start an agent because something happened: a request, a failed check, an alert, a new PR.
- Use a schedule only when no event exists, or when the absence of an event is the signal (backup
  verification, retention pruning).
- Every scheduled job states its purpose, its owner, what it does when there is nothing to do (exit
  before calling a model), and when to remove it.
- A run that keeps finding nothing should become less frequent, event-driven, or be deleted.

## 7. Fix the cause

- Reproduce the failure and name its cause before changing anything.
- If the same problem comes back after a fix, stop patching and re-examine the diagnosis.
- Fix it where it starts: a wrong agent result usually means an unclear brief, description or skill,
  so correct that file, not only this output.
- If only a stopgap is possible now, say so and add a row to `docs/audits/DEBT_REGISTER.md`.

## 8. Audit agents and skills

When the user asks for an audit, check the points below. If they want agents used, give the audit to
one that did not write the file.

- Does the description trigger on the right requests, and only those?
- Does it overlap with, or contradict, another agent, a skill or `CLAUDE.md`?
- Do the paths, commands and tool names in it still exist?
- Which steps are fixed and could be a script? Which text could go without changing behaviour?
- Is there evidence that it is used and works?

Report findings with evidence and a proposed change. The user approves deletions and merges.

## 9. Done means shown

- Claim completion only with evidence from this session: test output, a real run, a screenshot, a
  health check, a merged PR.
- An agent's report is a claim. Check the diff or rerun the key check before passing it on.
- For a new or changed skill, agent or hook, run it on one real task and report what happened.
- State what was not checked. "Written but not run" is a valid status; "done" is not a synonym for it.
