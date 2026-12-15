# coding=utf-8
from ansible.utils.color import stringc


def color(name):
    def colorize(text, bold=False):
        # ansible's "bright" colors use the bold attribute
        return stringc(text, f"bright {name}" if bold else name)
    return colorize


color_code = color("cyan")  # for underlying bash commands that are being run
color_error = color("red")  # for errors, things that have gone wrong (irrecoverably)
color_highlight = color("yellow")  # for highlighting the thing the user is most likely to use
color_notice = color("yellow")  # for notices, "PSAs", or important FYIs to the user
color_success = color("green")  # for success messages
color_summary = color("blue")  # for useful summarizing output in a sea of verbose output
color_warning = color("magenta")  # for warnings about things likely to be problematic
color_link = color("blue")  # for hyperlinks

# for diffs
color_added = color("green")
color_removed = color("red")
color_unchanged = color("cyan")
color_changed = color("yellow")

# For future reference here are the ansible colors
#
# https://docs.ansible.com/ansible/latest/reference_appendices/config.html?highlight=colors
#
# COLOR_CHANGED: yellow  # Defines the color to use on ‘Changed’ task status
# COLOR_CONSOLE_PROMPT: white  # Defines the default color to use for ansible-console
# COLOR_DEBUG: dark gray  # Defines the color to use when emitting debug messages
# COLOR_DEPRECATE: purple  # Defines the color to use when emitting deprecation messages
# COLOR_DIFF_ADD: green  # Defines the color to use when showing added lines in diffs
# COLOR_DIFF_LINES: cyan  # Defines the color to use when showing diffs
# COLOR_DIFF_REMOVE: red  # Defines the color to use when showing removed lines in diffs
# COLOR_ERROR: red  # Defines the color to use when emitting error messages
# COLOR_HIGHLIGHT: white  # Defines the color to use for highlighting
# COLOR_OK: green  # Defines the color to use when showing ‘OK’ task status
# COLOR_SKIP: cyan  # Defines the color to use when showing ‘Skipped’ task status
# COLOR_UNREACHABLE: bright red  # Defines the color to use on ‘Unreachable’ status
# COLOR_VERBOSE: blue  # Defines the color to use when emitting verbose messages.
#                      # i.e those that show with ‘-v’s.
# COLOR_WARN: bright purple  # Defines the color to use when emitting warning messages
