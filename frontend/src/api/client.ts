/**
 * Compatibility assembly for application API imports.
 *
 * Feature code may keep importing from `@/api/client`, while each implementation lives in
 * a cohesive domain module that depends only on the shared HTTP transport (and explicit
 * domain types where needed). New endpoint families belong in `domains/*`, not in this file.
 */
export * from "@/api/transport";
export * from "@/api/domains/assets";
export * from "@/api/domains/documents";
export * from "@/api/domains/capabilities";
export * from "@/api/domains/boards";
export * from "@/api/domains/collaboration";
export * from "@/api/domains/cloud";
export * from "@/api/domains/confirmations";
export * from "@/api/domains/browser";
export * from "@/api/domains/editor";
export * from "@/api/domains/entities";
export * from "@/api/domains/feishu";
export * from "@/api/domains/generation";
export * from "@/api/domains/home";
export * from "@/api/domains/identity";
export * from "@/api/domains/jobs";
export * from "@/api/domains/localServices";
export * from "@/api/domains/notes";
export * from "@/api/domains/notifications";
export * from "@/api/domains/plugins";
export * from "@/api/domains/providers";
export * from "@/api/domains/publish";
export * from "@/api/domains/referenceLibrary";
export * from "@/api/domains/remoteAccess";
export * from "@/api/domains/agentApps";
export * from "@/api/domains/agentHooks";
export * from "@/api/domains/scenes";
export * from "@/api/domains/scheduler";
export * from "@/api/domains/sessions";
export * from "@/api/domains/settings";
export * from "@/api/domains/shares";
export * from "@/api/domains/shots";
export * from "@/api/domains/skills";
export * from "@/api/domains/stock";
export * from "@/api/domains/speech";
export * from "@/api/domains/studioCreative";
export * from "@/api/domains/studioModels";
export * from "@/api/domains/workflows";
export * from "@/api/domains/workflowTriggers";
export * from "@/api/domains/workspaces";
