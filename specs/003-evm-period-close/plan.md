# Plan

1. Reuse Full EVM baseline, measure, native project permissions and existing calculation logic. The cutoff uses the measure data date. Require an individually identified accounting source reference from the planner.
2. Add period close records with source FKs, unique active project/date and state transition guards. Serialize close with its source rows to preserve the approved inputs.
3. Add Full EVM read, submit, approve and reject actions. Display the existing calculation values as frozen cumulative period metrics. Keep forecast evaluation separate from approval.
4. Verify migration, authorization, positive and negative transition paths, historical reporting, UI, and compatibility with older measures.
