import { docker, e2eTarget } from "./isolation";

// Refuse the whole run before any browser opens if it would reach the developer's stack.
export default function globalSetup() {
  const { project, webUrl } = e2eTarget(process.env, docker);
  console.log(`e2e target: ${project} at ${webUrl}`);
}
