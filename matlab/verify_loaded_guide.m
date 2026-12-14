function report = verify_loaded_guide(cstPid, creationTime)
%VERIFY_LOADED_GUIDE Run the included RC example against a pinned, empty CST.
% This creates one new experiment and runs one job through the foreground CLI.
% The saved request stays local so interruption can be investigated by run ID.
arguments
    cstPid (1,1) double {mustBeInteger,mustBePositive}
    creationTime (1,1) string
end
root = string(fileparts(fileparts(mfilename('fullpath'))));
call = @(args) autocst("research", args);
session = call(["session", string(cstPid), "--creation-time", creationTime]);
assert(session.connected && session.empty_session, "Use a dedicated, empty CST instance.");
specPath = fullfile(root, "examples", "lumped-waveguide-experiment.json");
job = jsondecode(fileread(fullfile(root, "examples", "lumped-waveguide-job.json")));
job.cst_pid = cstPid;
job.cst_creation_time = session.cst_creation_time;
% MATLAB collapses one-element JSON arrays of objects to scalar structs.
job.lumped_elements = {job.lumped_elements};
experiment = call(["create-experiment", specPath]);
jobPath = fullfile(root, ".autocst", "experiments", experiment.experiment_id, "matlab-job.json");
if ~isfolder(fileparts(jobPath))
    mkdir(fileparts(jobPath));
end
writelines(string(jsonencode(job)), jobPath, Encoding="UTF-8");
prepared = call(["prepare", string(experiment.experiment_id), jobPath]);
assert(prepared.job.cst_pid == cstPid && string(prepared.job.cst_creation_time) == creationTime);
queued = call(["submit-prepared", string(prepared.prepared_id), "--idempotency-key", "matlab-guide-1"]);
runId = string(queued.run_id);
fprintf("AutoCST run %s\n", runId);
finished = call(["run-one", runId]);
assert(string(finished.state) == "completed", "Inspect run %s, state %s", runId, finished.state);
evidence = call(["results", runId]);
assert(evidence.result.solver_success && evidence.result.numerical_validity.passed);
assert(evidence.result.lumped_elements.dissipative);
% A retry must return the same immutable result without issuing another start.
again = call(["run-one", runId]);
assert(strcmp(again.updated_utc, finished.updated_utc) && strcmp(again.run_id, finished.run_id));
report = struct("run_id",runId,"state",string(finished.state),"reused_receipt",true, ...
    "sample_count",evidence.result.numerical_validity.sample_count, ...
    "target_status",string(evidence.analysis.target_status));
end
