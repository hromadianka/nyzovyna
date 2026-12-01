// The one place that builds an editor, so every form gets the same plugins, language and licence.
// The plugin set matches the CKEditor 5 classic build used before, so text saved with it opens without losing markup.
function createEditor(element, options) {
    var C = CKEDITOR;
    // The site header is fixed, so the toolbar that sticks to the viewport has to stop below it, not draw over it.
    var header = document.querySelector('header');
    return C.ClassicEditor.create(element, {
        ui: {viewportOffset: {top: header ? header.offsetHeight : 0}},
        // The GPL key is valid only for editor files served from this site, which is why they live in static/vendor.
        licenseKey: 'GPL',
        language: 'uk',
        plugins: [
            C.Essentials, C.Autoformat, C.BlockQuote, C.Bold, C.Italic, C.Heading, C.Link, C.List, C.Indent,
            C.Paragraph, C.Image, C.ImageCaption, C.ImageStyle, C.ImageToolbar, C.ImageUpload, C.PictureEditing,
            C.MediaEmbed, C.PasteFromOffice, C.Table, C.TableToolbar, C.TextTransformation
        ].concat(options.extraPlugins || []),
        toolbar: options.toolbar,
        // Off: it adds ck-list-marker-* classes to list items, which the old build never wrote and the site does not style.
        list: {enableListItemMarkerFormatting: false},
        image: {toolbar: ['imageTextAlternative', 'toggleImageCaption', 'imageStyle:inline', 'imageStyle:block', 'imageStyle:side']},
        table: {contentToolbar: ['tableColumn', 'tableRow', 'mergeTableCells']}
    }).then(function (editor) {
        // The header changes height with the window width (see updateHeaderMargin in base.html).
        window.addEventListener('resize', function () {
            if (header) editor.ui.viewportOffset = {top: header.offsetHeight};
        });
        return editor;
    });
}
