# Scope

This document contains the notes and features I'd like to target for the next upgrade of this app. 

# Bugs

1. When editing a description for a level, the cursor repeatedly returns to the start of the text every second or two after an edit, requiring the user to put it back every time
2. If you pin the status on a parent bone, but then move its children to another place, the "pinned" label remains
3. When the diagram is filtered, clicking one of the filtered options makes the text visible but then deselecting the focused item leaves its text dark and more visible even after it loses focus. I think when a filter is applied, the current selection should be nulled, and filtered items in the diagram should not be selectable.


# Enhancements

1. In the bone table, it would be useful to have an indication of the total number of tasks associated with the bone ( like 2 of 10 meaning two open, ten total, eight closed). This gives a sense of progress but also identifies which open bones have no active efforts defined yet.
2. When a bone's level is changed, ask if the user would like to create an evidence log with details on the change
3. Similarly, on closing a task from a bone, ask if the user would like to create an evidence log with details on the closure, if yes, an evidence log gets created with a template including a link to the task, a copy of the tasks details, and details section header
4. Dropdown boxes in the details panel of bones can change accidentally by moving the scroll wheel with the mouse hovering over them. Can this be disabled?
5. Could a preset selection of svg icons be used for tasks instead of the text symbols? In theory it would render nicer and be more consistent. I can collect a number of svgs to start with.
6. The timeline can be useful, it would be nice to select what types of details show up in it, like task changes, bone level changes, etc. Though this could be potentially tied into a new feature I'll discuss later. 
7. All exports should have a date appended to the suggested file name with the format YYYY-MM-DD_name
8. Bone list on tasks should get sorted automatically by section number

# New Features

1. Add a new form of data called events. Events are noteworthy things that have happened around the problem. The user provides the time and date, a title, and a description, the app tracks Ids and created and updated times like bones and tasks. Events are mostly managed separately from the bones and tasks, but can be linked in the evidence log and will get their own window like the current timeline and task windows.
    1. The event panel can be viewed as either a sorted table view list of events by date or as a scrollable rendered timeline view represented by a line (time axis) and events placed along it. Long stretches of time with no event could be broken up with some kind of indicator / icon on the line. Based on a configurable duration. Screen space regarding where the panel is placed should be considered carefully. The panel does not need to be visible all the time, rather something that can be toggled or replace another view on the screen. 
    2. It should allow events in the future, but those should be rendered differently
    3. The intent of this view is to track the timeline of major events having to do with the underlying investigation, so you can see at a glance what happened, and when it happened relative to other events. 