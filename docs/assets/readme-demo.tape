# Records docs/assets/readme-demo.gif, the terminal recording at the top of the README.
#
# Re-record whenever examples/embedded/readme_demo.py or its output changes:
#
#   brew install vhs      # or see https://github.com/charmbracelet/vhs
#   pip install -e '.[embedded]'
#   vhs docs/assets/readme-demo.tape
#
# Run from the repository root with the environment that has `authzai[embedded]` active.

Output docs/assets/readme-demo.gif

Set Shell "bash"
Set FontSize 15
Set Width 1400
Set Height 500
Set Padding 24
Set Theme "GitHub Dark"
Set TypingSpeed 40ms

Hide
Type "export PS1='$ ' && clear"
Enter
Show

Type "tail -n +11 examples/embedded/readme_demo.py"
Sleep 400ms
Enter
Sleep 3s

Type "python examples/embedded/readme_demo.py"
Sleep 400ms
Enter
Wait+Screen@20s /at hop/
Sleep 4s
