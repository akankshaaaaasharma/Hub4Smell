# Goal and scope
The client asked us to prototype an AI-assisted pipeline that runs once a month and does the following:

• Searches for papers about human smell test data, using the client's keyword list.
• Reads each paper section by section to find out whether the data is available and how to get it.
• If the data is available, collects it and stages it for the Hub4Smell repository.
• If it is not directly available but there is a way to ask, finds the corresponding author, drafts an email, sends it (with approval), reads the reply, and stages any data received.
• Never processes the same paper twice across monthly runs.


## In scope for the prototype: 
discovery, duplicate checking, screening, full-text reading, access-type extraction, routing, email drafting, reply classification, staging records, an audit log, and a monthly scheduler.

## Out of scope:
loading data into the live Hub4Smell repository without approval, binding legal interpretation of licenses or data agreements, and emailing real authors during testing.