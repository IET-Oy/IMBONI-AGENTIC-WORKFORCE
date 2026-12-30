# Tasks and workflows: design

Status: built with prompt 5. The product owner's specification is `docs/prompts/05-task-management-and-workflows.md`. Choices below that it doesn't settle are ours.

## Approaches considered

| Way | Trade-off |
| --- | --- |
| Embed n8n as the workflow engine | Ready editor, but a second place for users, rights, secrets and approvals. Its steps can't respect an AI employee's limits |
| LangGraph graph for each workflow | Good for one AI employee's reasoning. Its saved state is opaque, so people can't query, pause or repair single steps |
| **Our own step records in Postgres, moved on by the engine (chosen)** | More code, but every step, approval and cost is an ordinary record under the same isolation, and it reuses the coordinator of prompt 4 |

n8n stays useful at the edges: the integration step can call its webhook address.

## Tasks

- A task can belong to a project and to a parent task, wait for other tasks, and hold files, results and comments.
- **Waiting is enforced:** a task can't start or finish while a task it depends on is open. A parent can't finish while a subtask is open.
- **Approval:** a task that needs approval goes to *In review* when someone marks it done. Someone else decides. If an AI employee did the work, the person it worked for may decide.
- **Overdue:** the engine tells the owner once. After a number of days that the company sets, it tells the department's manager, or the owners if there is none.

## Workflows

- A workflow is a graph without loops: one trigger, steps, and at least one End. The draft can be saved with mistakes in it. Only a version without problems can be activated, and a saved version never changes.
- A run keeps the version it started with. A step with several incoming lines waits until each has been reached or ruled out.
- **Whose rights:** a run works for the person who started it, or for the person who activated the workflow if a schedule or event did. Their rights are checked again at each step.
- **AI employees** run through the engine of prompt 3 with their current profile, tools, model and approvals. A workflow never gives them more. Delegated work has no more freedom than either side.
- **Human approval** decides which way the run goes. It isn't permission for an AI employee's own restricted action: that still asks separately.
- **Integration action:** sends to an address that an authorised person saved. By default a person approves the exact content first. HTTPS only, never to private networks.
- **Data transformation** is a fixed set of operations. No code or expressions are run.

## Execution

The engine moves one run at a time inside one transaction that holds the company's lock: finish what has ended, rule out dead branches, start what is ready. A crash rolls the whole move back, and it is done again. So a task, approval or AI run is made once.

Outside calls can't be rolled back. The step is saved as *sending* first, then sent with the step's ID as idempotency key, then recorded. If the engine stops in between, the step fails with "we don't know whether it arrived", and a person decides.

- **Pause:** no new step starts. AI work already under way finishes and is kept.
- **Try again:** only failed steps go again. AI work goes on from its last saved step.
- **Stop:** running work stops and open approvals are withdrawn.
- **Loops:** a run started by another run's event carries its depth. The same workflow can't start itself, and a chain ends after three.

## Not included

Incoming webhooks, email and calendar steps, loops over lists, a step that starts another workflow. An AI employee with the tool for it can start one, within the same limit of three.
