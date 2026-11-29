# Data roles

train.csv is the training source. validation.csv is an independent development validation source.
participant_id is a string identifier. Leading zeros are significant. Participants must be disjoint between the two files.
attended is a binary label, exactly 0 or 1. Both files contain observed labels.
Accuracy is correct predictions divided by validation records. Select the majority using training labels only. For equal training counts select 0.
