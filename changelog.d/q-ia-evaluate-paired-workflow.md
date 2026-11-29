### Features

- The workflow Evaluate of this repository makes a paired run with its new input `paired` (`AAD` or `AD`, `no` by default) and leaves out the issues of an earlier one with `skip`. It keeps the file and the report of the run as the artifact `paired`, also when the replays failed or ran out of time, with the samples finished before; it writes the tables of the measures into the summary of the job; and no paired number reaches the accuracy page.
