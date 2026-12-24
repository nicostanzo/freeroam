# A small WinForms window for FreeRoam's smoke test: a text box, a button and
# a label that echoes the text when the button is pressed.
Add-Type -AssemblyName System.Windows.Forms
$form = New-Object System.Windows.Forms.Form
$form.Text = "FreeRoam Test"
$form.Width = 420; $form.Height = 220
$form.StartPosition = "Manual"; $form.Left = 200; $form.Top = 200
$box = New-Object System.Windows.Forms.TextBox
$box.Name = "Message"; $box.AccessibleName = "Message"
$box.Left = 20; $box.Top = 20; $box.Width = 360
$btn = New-Object System.Windows.Forms.Button
$btn.Text = "Confirm"; $btn.Left = 20; $btn.Top = 60; $btn.Width = 120
$lbl = New-Object System.Windows.Forms.Label
$lbl.Text = "Waiting"; $lbl.Left = 20; $lbl.Top = 110; $lbl.Width = 360
$btn.Add_Click({ $lbl.Text = "Received: " + $box.Text })
$form.Controls.AddRange(@($box, $btn, $lbl))
[void]$form.ShowDialog()
