import { TaskDetailClient } from "./TaskDetailClient";

export default async function TaskDetailPage(props: PageProps<"/tasks/[taskId]">) {
  const { taskId } = await props.params;
  return <TaskDetailClient taskId={taskId} />;
}
