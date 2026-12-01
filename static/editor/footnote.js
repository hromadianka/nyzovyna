// A footnote is one inline object holding its text: <sup class="footnote" data-note="..."></sup>.
// The number is not stored; the editor counts the markers in CSS and the site numbers them when it renders the article.
(function () {
    var C = CKEDITOR;

    class FootnoteCommand extends C.Command {
        refresh() {
            var selection = this.editor.model.document.selection;
            var selected = selection.getSelectedElement();
            this.value = selected && selected.is('element', 'footnote') ? selected.getAttribute('note') : null;
            this.isEnabled = this.editor.model.schema.checkChild(selection.getFirstPosition(), 'footnote');
        }

        execute(note) {
            var model = this.editor.model;
            model.change(function (writer) {
                var selected = model.document.selection.getSelectedElement();
                if (selected && selected.is('element', 'footnote')) {
                    writer.setAttribute('note', note, selected);
                } else {
                    model.insertObject(writer.createElement('footnote', {note: note}), null, null, {setSelection: 'after'});
                }
            });
        }
    }

    class FootnoteEditing extends C.Plugin {
        static get pluginName() { return 'FootnoteEditing'; }
        static get requires() { return [C.Widget]; }

        init() {
            var editor = this.editor;
            editor.model.schema.register('footnote', {inheritAllFrom: '$inlineObject', allowAttributes: ['note']});

            editor.conversion.for('upcast').elementToElement({
                // Only the element this plugin writes; a foreign <sup class="footnote"> has no note to keep.
                view: {name: 'sup', classes: 'footnote', attributes: {'data-note': true}},
                model: function (viewElement, conversion) {
                    return conversion.writer.createElement('footnote', {note: viewElement.getAttribute('data-note')});
                }
            });
            editor.conversion.for('dataDowncast').elementToElement({
                model: {name: 'footnote', attributes: ['note']},
                view: function (modelElement, conversion) {
                    return conversion.writer.createEmptyElement(
                        'sup', {class: 'footnote', 'data-note': modelElement.getAttribute('note')});
                }
            });
            editor.conversion.for('editingDowncast').elementToElement({
                model: {name: 'footnote', attributes: ['note']},
                view: function (modelElement, conversion) {
                    var marker = conversion.writer.createContainerElement(
                        'sup', {class: 'footnote', title: modelElement.getAttribute('note')});
                    return C.toWidget(marker, conversion.writer, {label: 'Примітка'});
                }
            });
            editor.commands.add('footnote', new FootnoteCommand(editor));
        }
    }

    class FootnoteFormView extends C.View {
        constructor(locale) {
            super(locale);
            this.focusTracker = new C.FocusTracker();
            this.keystrokes = new C.KeystrokeHandler();
            this.noteInput = new C.LabeledFieldView(locale, C.createLabeledTextarea);
            this.noteInput.label = 'Текст примітки';
            this.saveButton = this.button(locale, 'Зберегти', C.IconCheck, 'ck-button-action');
            this.saveButton.type = 'submit';
            this.cancelButton = this.button(locale, 'Скасувати', C.IconCancel, '');
            this.cancelButton.delegate('execute').to(this, 'cancel');
            // Tab would otherwise leave the form for the page behind it: the editor's buttons are not tab stops.
            this.focusables = new C.ViewCollection();
            this.focusCycler = new C.FocusCycler({
                focusables: this.focusables, focusTracker: this.focusTracker, keystrokeHandler: this.keystrokes,
                actions: {focusPrevious: 'shift + tab', focusNext: 'tab'}
            });
            this.keystrokes.set('Esc', (data, cancel) => {
                this.fire('cancel');
                cancel();
            });
            this.setTemplate({
                tag: 'form',
                attributes: {class: ['ck', 'ck-footnote-form'], tabindex: '-1'},
                children: [
                    this.noteInput,
                    {tag: 'div', attributes: {class: ['ck', 'ck-footnote-form__actions']}, children: [this.saveButton, this.cancelButton]}
                ]
            });
        }

        button(locale, label, icon, className) {
            var button = new C.ButtonView(locale);
            button.set({label: label, icon: icon, tooltip: true, withText: true, class: className});
            return button;
        }

        render() {
            super.render();
            C.submitHandler({view: this});
            [this.noteInput, this.saveButton, this.cancelButton].forEach(view => {
                this.focusables.add(view);
                this.focusTracker.add(view.element);
            });
            this.keystrokes.listenTo(this.element);
        }

        destroy() {
            super.destroy();
            this.focusTracker.destroy();
            this.keystrokes.destroy();
        }

        focus() {
            this.noteInput.focus();
        }
    }

    class FootnoteUI extends C.Plugin {
        static get pluginName() { return 'FootnoteUI'; }
        static get requires() { return [C.ContextualBalloon]; }

        init() {
            var editor = this.editor;
            var command = editor.commands.get('footnote');
            this.balloon = editor.plugins.get(C.ContextualBalloon);
            this.form = new FootnoteFormView(editor.locale);

            // Arrow functions: the emitter, not the plugin, is `this` inside a listenTo callback.
            this.listenTo(this.form, 'submit', () => {
                var note = this.form.noteInput.fieldView.element.value.trim();
                if (!note) {
                    this.form.noteInput.errorText = 'Введіть текст примітки.';
                    return;
                }
                editor.execute('footnote', note);
                this.hide();
            });
            this.listenTo(this.form, 'cancel', () => this.hide());
            // The field grows with its text; a balloon that opened above the marker would otherwise grow over it.
            this.listenTo(this.form.noteInput.fieldView, 'update', () => {
                if (this.balloon.visibleView === this.form) this.balloon.updatePosition();
            });
            C.clickOutsideHandler({
                emitter: this.form,
                activator: () => this.balloon.visibleView === this.form,
                contextElements: () => [this.balloon.view.element],
                callback: () => this.hide()
            });

            editor.ui.componentFactory.add('footnote', locale => {
                var button = new C.ButtonView(locale);
                button.set({label: 'Примітка', withText: true, tooltip: true});
                button.bind('isEnabled').to(command);
                button.bind('isOn').to(command, 'value', value => value !== null);
                this.listenTo(button, 'execute', () => this.show());
                return button;
            });
        }

        destroy() {
            super.destroy();
            this.form.destroy();
        }

        show() {
            var view = this.editor.editing.view;
            var field = this.form.noteInput;
            this.balloon.add({
                view: this.form,
                position: {target: () => view.domConverter.viewRangeToDom(view.document.selection.getFirstRange())}
            });
            field.errorText = null;
            // Cleared first: the field's value does not follow typing, so setting the text it already holds
            // would change nothing and a draft the editor cancelled would still be shown.
            field.fieldView.reset();
            field.fieldView.value = this.editor.commands.get('footnote').value || '';
            this.form.focus();
        }

        hide() {
            if (this.balloon.hasView(this.form)) this.balloon.remove(this.form);
            this.editor.editing.view.focus();
        }
    }

    window.Footnote = class Footnote extends C.Plugin {
        static get pluginName() { return 'Footnote'; }
        static get requires() { return [FootnoteEditing, FootnoteUI]; }
    };
})();
